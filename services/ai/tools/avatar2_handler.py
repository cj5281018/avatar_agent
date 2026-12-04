"""Ordinary chat integration with the private department tool gateway."""
from __future__ import annotations

import json
import logging
import os
import time
import asyncio
import weakref

import httpx

from tools.registry import ToolResult

logger = logging.getLogger(__name__)


class Avatar2ToolHandler:
    _clients = weakref.WeakKeyDictionary()
    _catalog_cache = {}

    @classmethod
    def shared_client(cls):
        loop = asyncio.get_running_loop()
        client = cls._clients.get(loop)
        if client is None or client.is_closed:
            client = cls._clients[loop] = httpx.AsyncClient(timeout=20, trust_env=False)
        return client

    @classmethod
    async def close_client(cls):
        client = cls._clients.pop(asyncio.get_running_loop(), None)
        if client is not None:
            await client.aclose()

    @classmethod
    def clear_catalog_cache(cls):
        cls._catalog_cache.clear()

    async def catalog(self):
        try:
            ttl = float(os.getenv("AVATAR2_CATALOG_CACHE_TTL", "30"))
        except ValueError:
            ttl = 30
        cached = self._catalog_cache.get(self.endpoint)
        if ttl > 0 and cached is not None and time.monotonic() - cached[0] < ttl:
            return cached[1]
        reply = await self.shared_client().get(self.endpoint + "/internal/catalog", headers=self.headers)
        reply.raise_for_status()
        payload = reply.json()
        tools = payload.get("tools") if isinstance(payload, dict) else None
        if not isinstance(tools, dict):
            return {}
        if ttl > 0:
            self._catalog_cache[self.endpoint] = (time.monotonic(), tools)
        return tools

    def __init__(self, endpoint, secret, user_id):
        self.endpoint = endpoint.rstrip("/")
        self.headers = {"Authorization": "Bearer " + secret}
        self.user_id = user_id
        self.tools = {}

    async def request(self, path, body):
        return await self.shared_client().post(
            self.endpoint + path, headers=self.headers,
            json={"user_id": self.user_id, **body},
        )

    @classmethod
    async def discover(cls, user_id):
        endpoint = os.getenv("AVATAR2_GATEWAY_URL")
        secret = os.getenv("AVATAR2_INTERNAL_TOKEN")
        if not (endpoint and secret and user_id):
            return None
        handler = cls(endpoint, secret, user_id)
        try:
            reply = await handler.request("/internal/tools/list", {})
            if reply.status_code == 403:
                return None
            reply.raise_for_status()
            try:
                catalog = await handler.catalog()
            except (httpx.HTTPError, ValueError):
                catalog = {}
            for tool in reply.json()["tools"]:
                metadata = catalog.get(tool["name"]) if isinstance(catalog, dict) else None
                handler.tools[tool["name"]] = {
                    "name": tool["name"], "description": tool["description"],
                    "input_schema": tool["inputSchema"],
                    "trace": metadata if isinstance(metadata, dict) else {},
                }
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            logger.warning("Avatar2 tool discovery failed")
            return None
        return handler

    def get_tools(self):
        return list(self.tools.values())

    def can_handle(self, name):
        return name in self.tools

    def trace_metadata(self, name):
        tool = self.tools.get(name) or {}
        meta = tool.get("trace") or {}
        allowed = {}
        for key in ("department", "departmentName", "action", "pluginVersion"):
            value = meta.get(key)
            if isinstance(value, str) and len(value) <= 80:
                allowed[key] = value
        return allowed

    def requires_approval(self, name):
        policy = (self.tools.get(name) or {}).get("trace", {}).get("policy")
        if policy == "read":
            return False
        if policy == "draft":
            # A draft only proposes; the employee confirms it outside the model
            # loop. Exposing it for execution is safe without a tool approval.
            return False
        # write, unknown or missing metadata: require approval (deny by default).
        return True

    async def execute(self, name, arguments, context):
        if context.user_id != self.user_id or not self.can_handle(name):
            return self.error("工具或员工身份不匹配")
        try:
            response = await self.request(
                "/internal/tools/call", {"name": name, "arguments": arguments, "chat_id": context.chat_id}
            )
            if response.status_code == 403:
                return self.error("员工绑定不可用，请检查绑定状态", code="binding_required")
            if not response.is_success:
                code, message = "tool_error", "工具执行失败"
                try:
                    detail = response.json().get("detail")
                    if isinstance(detail, dict) and isinstance(detail.get("errorCode"), str):
                        code = detail["errorCode"][:40]
                        if isinstance(detail.get("message"), str):
                            message = detail["message"][:120]
                except ValueError:
                    pass
                return self.error(message, code=code)
            data = response.json()
            card = data.get("uiCard") if isinstance(data, dict) else None
            if isinstance(card, dict) and isinstance(card.get("operationId"), str) and card["operationId"].strip():
                guidance = card.get("guidance")
                data["responseGuidance"] = (
                    guidance if isinstance(guidance, str) and guidance.strip()
                    else "请提示用户核对业务确认卡并手动确认。不要声称操作已经提交。"
                )
            return ToolResult(content=[{"type": "text", "text": json.dumps(data, ensure_ascii=False)}])
        except (httpx.HTTPError, ValueError):
            return self.error("部门工具暂时不可用")

    @staticmethod
    def error(message, code="tool_error"):
        payload = {"errorCode": code, "message": message}
        return ToolResult(
            content=[{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
            is_error=True,
        )

