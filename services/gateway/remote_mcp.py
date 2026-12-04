"""Streamable HTTP client and per-department circuit breaker."""
from __future__ import annotations

import asyncio
import json
import re
import time
from uuid import uuid4

import httpx

from .plugins import ActionContext, ActionError

PROTOCOL = "2025-11-25"
SUPPORTED_PROTOCOLS = {PROTOCOL, "2025-06-18", "2025-03-26", "2024-11-05"}
MAX_DEPARTMENT_REQUESTS = 8


class UpstreamFault(ActionError):
    """A transport failure that contributes to the circuit breaker."""


class ProtocolError(ActionError):
    def __init__(self):
        super().__init__("invalid_upstream_response", "部门服务返回了无效响应", 502)


class RpcError(ActionError):
    def __init__(self, error: dict):
        self.rpc_code = error.get("code")
        data = error.get("data")
        fallback = "invalid_arguments" if self.rpc_code == -32602 else "remote_error"
        code = business_code(data, fallback)
        super().__init__(code, "部门服务拒绝了请求", 400)


def business_code(value, fallback: str) -> str:
    code = value.get("errorCode", value.get("code")) if isinstance(value, dict) else None
    # Copy only a bounded machine identifier. Human messages and arbitrary error
    # data can contain internal paths, credentials or exception details.
    return code if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,39}", code) else fallback


class CircuitBreaker:
    def __init__(self, failure_threshold=3, recovery_timeout=30, clock=time.monotonic):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.clock = clock
        self.failures = 0
        self.opened_at = None
        self._opened_tick = None
        self._probe = False
        self._generation = 0

    def status(self) -> dict:
        state = "closed"
        if self._opened_tick is not None:
            elapsed = self.clock() - self._opened_tick
            state = "half_open" if elapsed >= self.recovery_timeout else "open"
        return {"state": state, "failureCount": self.failures, "openedAt": self.opened_at}

    def _permit(self):
        state = self.status()["state"]
        if state == "open" or self._probe:
            raise ActionError("upstream_unavailable", "该部门服务已触发熔断保护，请稍后重试", 503)
        self._probe = state == "half_open"
        return self._generation, self._probe

    def _open(self) -> None:
        self.opened_at = int(time.time() * 1000)
        self._opened_tick = self.clock()
        self._generation += 1

    async def run(self, operation):
        generation, probe = self._permit()
        try:
            result = await operation()
        except UpstreamFault:
            if generation == self._generation:
                self.failures += 1
                if probe or self.failures >= self.failure_threshold:
                    self._open()
            raise
        except ActionError:
            # A business response still proves transport health.
            if generation == self._generation:
                self._close()
            raise
        else:
            if generation == self._generation:
                self._close()
            return result
        finally:
            if probe:
                self._probe = False

    def _close(self):
        self.failures = 0
        self.opened_at = None
        self._opened_tick = None


class RemoteMcpClient:
    def __init__(self, url: str, *, client: httpx.AsyncClient, bearer_token=None,
                 timeout=5, breaker=None):
        self.url = url
        self.client = client
        self.bearer_token = bearer_token
        self.timeout = timeout
        self.breaker = breaker if breaker is not None else CircuitBreaker()
        self.session = None
        self.version = None
        self._initialize_lock = asyncio.Lock()
        self._inflight = 0

    async def _bounded(self, operation):
        async def timed():
            try:
                return await asyncio.wait_for(operation(), timeout=self.timeout)
            except (httpx.TimeoutException, asyncio.TimeoutError):
                raise UpstreamFault("timeout", "部门工具调用超时", 504) from None
            except httpx.RequestError:
                raise UpstreamFault("upstream_unavailable", "无法连接部门服务", 503) from None

        if self._inflight >= MAX_DEPARTMENT_REQUESTS and self.breaker.status()["state"] == "closed":
            raise ActionError("upstream_busy", "部门服务正在处理其他请求，请稍后重试", 503)
        self._inflight += 1
        try:
            return await self.breaker.run(timed)
        finally:
            self._inflight -= 1

    async def _rpc(self, method, params=None, *, identity=None, notification=False):
        request_id = uuid4().hex
        payload = {"jsonrpc": "2.0", "method": method}
        if not notification:
            payload["id"] = request_id
        if params is not None:
            payload["params"] = params
        headers = {"Accept": "application/json, text/event-stream"}
        if self.bearer_token:
            headers["Authorization"] = "Bearer " + self.bearer_token
        if self.session and method != "initialize":
            headers["Mcp-Session-Id"] = self.session
        if self.version and method != "initialize":
            headers["MCP-Protocol-Version"] = self.version
        if identity:
            headers.update(identity)
            headers["X-Avatar-Request-Id"] = request_id
        # Build directly so cookies from another registered department are never sent.
        request = httpx.Request(
            "POST", self.url, headers=headers, json=payload,
            extensions={"timeout": httpx.Timeout(self.timeout).as_dict()},
        )
        response = await self.client.send(request, auth=None, stream=True, follow_redirects=False)
        try:
            if response.status_code >= 500:
                raise UpstreamFault("upstream_unavailable", "部门服务暂不可用", 503)
            if response.status_code >= 400:
                if (response.status_code == 404 and self.session
                        and headers.get("Mcp-Session-Id") == self.session):
                    self.session = self.version = None
                raise ActionError("remote_http_error", "部门服务拒绝了请求", response.status_code)
            if response.status_code >= 300:
                raise ProtocolError()
            if notification:
                return {}
            message = await self._read_response(response, request_id)
            if "error" in message and isinstance(message["error"], dict):
                raise RpcError(message["error"])
            result = message.get("result")
            if not isinstance(result, dict):
                raise ProtocolError()
            if method == "initialize":
                self.session = response.headers.get("Mcp-Session-Id")
            return result
        finally:
            await response.aclose()

    async def _read_response(self, response, request_id):
        try:
            if response.headers.get("Content-Type", "").split(";", 1)[0].strip() == "text/event-stream":
                lines = []
                async for line in response.aiter_lines():
                    if line.startswith("data:"):
                        lines.append(line[5:].lstrip(" "))
                    elif not line and lines:
                        event = "\n".join(lines)
                        lines.clear()
                        if not event.strip():
                            continue
                        message = json.loads(event)
                        if isinstance(message, dict) and message.get("id") == request_id:
                            break
                else:
                    raise ProtocolError()
            else:
                message = json.loads(await response.aread())
        except (ValueError, UnicodeError):
            raise ProtocolError() from None
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or message.get("id") != request_id:
            raise ProtocolError()
        return message

    async def _initialize(self):
        async with self._initialize_lock:
            if self.version:
                return
            result = await self._rpc("initialize", {
                "protocolVersion": PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "avatar2", "version": "0.1.0"},
            })
            version = result.get("protocolVersion")
            if not isinstance(version, str) or version not in SUPPORTED_PROTOCOLS:
                raise ProtocolError()
            self.version = version
            try:
                await self._rpc("notifications/initialized", notification=True)
            except BaseException:
                self.version = self.session = None
                raise

    async def _list(self, kind):
        items, seen = [], set()
        method = kind + "/list"
        params = {}
        while True:
            result = await self._rpc(method, params)
            page = result.get(kind)
            if not isinstance(page, list) or any(not isinstance(item, dict) for item in page):
                raise ProtocolError()
            items.extend(page)
            cursor = result.get("nextCursor")
            if cursor is None:
                return items
            if not isinstance(cursor, str) or not cursor or cursor in seen:
                raise ProtocolError()
            seen.add(cursor)
            params = {"cursor": cursor}

    async def discover(self):
        async def discover():
            await self._initialize()
            tools = await self._list("tools")
            try:
                prompts = await self._list("prompts")
            except RpcError as exc:
                if exc.rpc_code != -32601:
                    raise
                prompts = []
            skills = []
            for prompt in prompts:
                name = prompt.get("name")
                arguments = prompt.get("arguments") or []
                if not isinstance(name, str) or not name or not isinstance(arguments, list):
                    raise ProtocolError()
                if any(not isinstance(arg, dict) for arg in arguments):
                    raise ProtocolError()
                if any(arg.get("required") for arg in arguments):
                    continue
                try:
                    document = await self._rpc("prompts/get", {"name": name})
                except RpcError as exc:
                    if exc.rpc_code != -32601:
                        raise
                    break
                messages = document.get("messages")
                if not isinstance(messages, list) or any(not isinstance(msg, dict) for msg in messages):
                    raise ProtocolError()
                texts = []
                for message in messages:
                    content = message.get("content")
                    if isinstance(content, dict) and content.get("type") == "text":
                        value = content.get("text")
                        if isinstance(value, str) and value.strip():
                            texts.append(value)
                if texts:
                    skills.append((prompt, "\n\n".join(texts)))
            return tools, skills

        return await self._bounded(discover)

    async def call(self, name: str, ctx: ActionContext, arguments: dict) -> dict:
        async def call():
            employee = dict(ctx.employee or {})
            identity = {
                "X-Avatar-User-Id": ctx.user_id,
                "X-Avatar-Employee-Id": employee.get("id") or "",
                "X-Avatar-Role": employee.get("role") or "",
                "X-Avatar-Chat-Id": ctx.chat_id or "",
            }
            await self._initialize()
            result = await self._rpc("tools/call", {"name": name, "arguments": arguments}, identity=identity)
            structured = result.get("structuredContent")
            if result.get("isError") is True:
                if not isinstance(structured, dict):
                    content = result.get("content")
                    first = content[0] if isinstance(content, list) and content else None
                    if isinstance(first, dict) and isinstance(first.get("text"), str):
                        try:
                            structured = json.loads(first["text"])
                        except ValueError:
                            pass
                raise ActionError(business_code(structured, "remote_tool_error"), "部门工具执行失败")
            return structured if isinstance(structured, dict) else result

        return await self._bounded(call)

