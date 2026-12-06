"""Ordinary chat integration with the private department tool gateway."""
from __future__ import annotations

import json
import logging
import os
import time
import asyncio
import weakref

import httpx

from avatar2_state import extract_avatar2_state
from tools.registry import ToolResult

logger = logging.getLogger(__name__)
_LOAD_DEPARTMENT = "load_department_tools"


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
        return (await self.catalog_metadata()).get("tools", {})

    async def catalog_metadata(self):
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
        if not isinstance(payload, dict) or not isinstance(payload.get("tools"), dict):
            return {}
        if ttl > 0:
            self._catalog_cache[self.endpoint] = (time.monotonic(), payload)
        return payload

    def __init__(self, endpoint, secret, user_id):
        self.endpoint = endpoint.rstrip("/")
        self.headers = {"Authorization": "Bearer " + secret}
        self.user_id = user_id
        self.tools = {}
        self.departments = {}
        self._skills = []
        self.loaded_departments: set[str] = set()
        self.lazy_tools = os.getenv("AVATAR2_LAZY_TOOLS", "1") != "0"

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
                metadata = await handler.catalog_metadata()
                catalog = metadata.get("tools", {})
            except (httpx.HTTPError, ValueError):
                metadata, catalog = {}, {}
            for tool in reply.json()["tools"]:
                tool_meta = catalog.get(tool["name"]) if isinstance(catalog, dict) else None
                handler.tools[tool["name"]] = {
                    "name": tool["name"], "description": tool["description"],
                    "input_schema": tool["inputSchema"],
                    "trace": dict(tool_meta) if isinstance(tool_meta, dict) else {},
                }
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            logger.warning("Avatar2 tool discovery failed")
            return None
        handler._configure_departments(metadata)
        return handler

    def _configure_departments(self, metadata):
        plugins = {
            plugin["id"]: plugin for plugin in metadata.get("plugins", [])
            if isinstance(plugin, dict) and isinstance(plugin.get("id"), str)
        }
        # The tool list is filtered by the gateway for this employee.
        # Plugin action metadata can supply grouping when trace metadata is absent.
        for department, plugin in plugins.items():
            for action in plugin.get("actions", []):
                tool = self.tools.get(action.get("tool"))
                if tool is not None:
                    tool["trace"].setdefault("department", department)
        for tool in self.tools.values():
            trace = tool["trace"]
            department = trace.get("department")
            if department:
                title = plugins.get(department, {}).get("displayName") or trace.get("departmentName") or department
                group = self.departments.setdefault(department, {"title": title, "tools": [], "skills": []})
                group["tools"].append(tool)
        for skill in metadata.get("skills", []):
            group = self.departments.get(skill.get("department"))
            if group is not None:
                self._skills.append(skill)
                group["skills"].append(skill["id"])

    def get_skills(self):
        return list(self._skills)

    def get_tools(self):
        if not self.lazy_tools:
            return list(self.tools.values())
        tools = [
            tool for tool in self.tools.values()
            if tool["trace"].get("department") in self.loaded_departments
        ]
        if self.departments:
            descriptions = []
            for department, group in self.departments.items():
                overview = "；".join(tool["description"] for tool in group["tools"])
                skills = "、".join(group["skills"]) or "无"
                descriptions.append(f"{department}（{group['title']}）：{overview}。Skill ID：{skills}")
            tools.append({
                "name": _LOAD_DEPARTMENT,
                "description": "按需加载部门业务工具。可访问部门：" + "；".join(descriptions),
                "input_schema": {
                    "type": "object",
                    "properties": {"department": {"type": "string"}},
                    "required": ["department"],
                    "additionalProperties": False,
                },
            })
        return tools

    def restore_loaded_departments(self, messages):
        if not self.lazy_tools:
            return
        departments = extract_avatar2_state(messages)["loaded_departments"]
        self.loaded_departments.update(self.departments.keys() & departments)

    def can_handle(self, name):
        if name == _LOAD_DEPARTMENT:
            return self.lazy_tools and bool(self.departments)
        tool = self.tools.get(name)
        return tool is not None and (
            not self.lazy_tools or tool["trace"].get("department") in self.loaded_departments
        )

    def _load_department(self, arguments):
        department = arguments.get("department")
        if not isinstance(department, str) or department not in self.departments:
            return self.error("该部门未知或当前员工无权访问", code="unknown_department")
        group = self.departments[department]
        self.loaded_departments.add(department)
        payload = {
            "department": department,
            "title": group["title"],
            "tools": [
                {"name": tool["name"], "description": tool["description"]}
                for tool in group["tools"]
            ],
            "skills": group["skills"],
            "guidance": "如任务涉及关联 SOP，请先用 load_skill 加载对应 Skill。"
            if group["skills"] else "可在下一轮调用部门业务工具。",
        }
        return ToolResult(content=[{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}])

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
        if name == _LOAD_DEPARTMENT:
            return False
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
        if context.user_id != self.user_id:
            return self.error("工具或员工身份不匹配", code="forbidden")
        if not self.can_handle(name):
            return self.error("工具或员工身份不匹配", code="unknown_tool")
        if name == _LOAD_DEPARTMENT:
            return self._load_department(arguments)
        try:
            response = await self.request(
                "/internal/tools/call", {"name": name, "arguments": arguments, "chat_id": context.chat_id}
            )
            if not response.is_success:
                code, message = (
                    ("binding_required", "员工绑定不可用，请检查绑定状态")
                    if response.status_code == 403 else
                    ("timeout", "部门工具调用超时") if response.status_code == 504 else
                    ("upstream_unavailable", "部门工具暂时不可用") if response.status_code >= 500 else
                    ("tool_error", "工具执行失败")
                )
                try:
                    body = response.json()
                    detail = body.get("detail") if isinstance(body, dict) else None
                    if isinstance(detail, dict) and isinstance(detail.get("errorCode"), str):
                        code = detail["errorCode"][:40]
                        if isinstance(detail.get("message"), str):
                            message = detail["message"][:120]
                        return self.error(message, code=code)
                except ValueError:
                    pass
                if response.status_code == 403:
                    return self.error("员工绑定不可用，请检查绑定状态", code="binding_required")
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
        except httpx.TimeoutException:
            return self.error("部门工具调用超时", code="timeout")
        except httpx.RequestError:
            return self.error("部门工具暂时不可用", code="upstream_unavailable")
        except (httpx.HTTPError, ValueError):
            return self.error("部门工具暂时不可用")

    @staticmethod
    def error(message, code="tool_error"):
        recovery = {
            "invalid_arguments": "核对工具参数和员工已提供的信息，最多修正并重试一次。仍失败时请说明缺少或无效的参数。",
            "forbidden": "停止重试，向员工说明当前权限不足。",
            "approval_required": "停止重试，向员工说明该动作需要人工确认。",
            "binding_required": "停止重试，向员工说明需要完成或更新员工绑定。",
            "unknown_department": "停止重试，向员工说明该部门不可访问或不存在。",
            "unknown_tool": "停止重试，向员工说明该工具不可用。",
            "upstream_unavailable": "停止重试，向员工说明部门服务暂时不可用。",
            "timeout": "停止重试，向员工说明工具调用超时。",
        }
        payload = {
            "errorCode": code, "message": message, "retryable": code == "invalid_arguments",
            "recoveryGuidance": recovery.get(code, "停止重试，向员工说明工具执行失败。"),
        }
        return ToolResult(
            content=[{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
            is_error=True,
        )

