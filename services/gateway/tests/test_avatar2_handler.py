from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import httpx
import pytest


@pytest.fixture
def handler_module(monkeypatch):
    root = Path(__file__).resolve().parents[3]
    if importlib.util.find_spec("anthropic") is None:
        registry = ModuleType("tools.registry")
        registry.ToolResult = SimpleNamespace
        monkeypatch.setitem(sys.modules, "tools.registry", registry)
    else:
        monkeypatch.syspath_prepend(str(root / "services/ai"))
    path = root / "services/ai/tools/avatar2_handler.py"
    spec = importlib.util.spec_from_file_location("test_avatar2_handler_module", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_client_cache_and_card(handler_module, monkeypatch):
    handler_type = handler_module.Avatar2ToolHandler
    monkeypatch.setenv("AVATAR2_GATEWAY_URL", "http://gateway")
    monkeypatch.setenv("AVATAR2_INTERNAL_TOKEN", "test")
    monkeypatch.setenv("AVATAR2_CATALOG_CACHE_TTL", "5")
    monkeypatch.delenv("AVATAR2_LAZY_TOOLS", raising=False)
    clock = SimpleNamespace(monotonic=lambda: now[0])
    now = [100]
    monkeypatch.setattr(handler_module, "time", clock)
    requests = []
    clients = []

    def respond(request):
        requests.append(request.url.path)
        if request.url.path.endswith("/list"):
            return httpx.Response(200, json={"tools": [
                {"name": "test", "description": "Test", "inputSchema": {}},
            ]})
        if request.url.path.endswith("/catalog"):
            return httpx.Response(200, json={
                "tools": {"test": {"department": "example"}},
                "plugins": [{"id": "example", "displayName": "示例部", "actions": [{"tool": "test"}]}],
                "skills": [{"id": "example_sop", "department": "example", "title": "示例规范", "instructions": "步骤1"}],
            })
        args = json.loads(request.content)["arguments"]
        if args.get("mode") == "forbidden":
            return httpx.Response(403, json={"detail": {"errorCode": "forbidden", "message": "无权执行"}})
        if args.get("mode") == "unbound":
            return httpx.Response(403, json={"detail": "请先绑定员工身份"})
        return httpx.Response(200, json={"uiCard": {
            "department": "example", "action": "draft", "operationId": "op_1", **args,
        }})

    async_client = httpx.AsyncClient

    def build_client(**kwargs):
        client = async_client(transport=httpx.MockTransport(respond), **kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr(handler_module.httpx, "AsyncClient", build_client)

    async def scenario():
        try:
            first = await handler_type.discover("user")
            second = await handler_type.discover("another")
            assert first.trace_metadata("test") == second.trace_metadata("test") == {"department": "example"}
            assert [s["id"] for s in first.get_skills()] == ["example_sop"]
            assert "示例部" in first.get_tools()[0]["description"]
            assert "example_sop" in first.get_tools()[0]["description"]
            assert requests.count("/internal/catalog") == 1
            now[0] += 6
            assert await handler_type.discover("user")
            assert requests.count("/internal/catalog") == 2
            assert requests.count("/internal/tools/list") == 3
            context = SimpleNamespace(user_id="user", chat_id="chat")
            loaded = await first.execute("load_department_tools", {"department": "example"}, context)
            assert not getattr(loaded, "is_error", False)
            for guidance in ("Review this example", None):
                args = {"guidance": guidance} if guidance else {}
                result = await first.execute("test", args, context)
                data = json.loads(result.content[0]["text"])
                assert data["responseGuidance"] == (
                    guidance or "请提示用户核对业务确认卡并手动确认。不要声称操作已经提交。"
                )
            forbidden = await first.execute("test", {"mode": "forbidden"}, context)
            assert json.loads(forbidden.content[0]["text"])["errorCode"] == "forbidden"
            unbound = await first.execute("test", {"mode": "unbound"}, context)
            assert json.loads(unbound.content[0]["text"])["errorCode"] == "binding_required"
            assert len(clients) == 1
        finally:
            await handler_type.close_client()
            handler_type.clear_catalog_cache()
        assert clients[0].is_closed

    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(scenario())
    finally:
        loop.close()



def test_progressive_department_tools(handler_module, monkeypatch):
    monkeypatch.delenv("AVATAR2_LAZY_TOOLS", raising=False)
    handler_type = handler_module.Avatar2ToolHandler
    sop = {"id": "hr_leave_sop", "department": "hr"}
    metadata = {
        "plugins": [
            {"id": "hr", "displayName": "人力资源", "actions": [{"tool": "hr_preview_leave"}]},
            {"id": "hidden", "displayName": "隐藏", "actions": [{"tool": "hidden_action"}]},
        ],
        "skills": [sop, {"id": "private", "department": "hidden"}],
    }

    def new_handler():
        handler = handler_type("http://gateway", "secret", "user")
        handler.tools["hr_preview_leave"] = {
            "name": "hr_preview_leave", "description": "预览请假", "input_schema": {}, "trace": {},
        }
        handler._configure_departments(metadata)
        return handler

    def names(handler):
        return {tool["name"] for tool in handler.get_tools()}

    async def scenario():
        handler = new_handler()
        assert names(handler) == {"load_department_tools"}
        description = handler.get_tools()[0]["description"]
        assert all(text in description for text in ("人力资源", "hr_leave_sop", "预览请假"))
        assert "隐藏" not in description
        assert handler.get_skills() == [sop]
        assert not handler.requires_approval("load_department_tools")
        assert not handler.can_handle("hr_preview_leave")
        context = SimpleNamespace(user_id="user")
        unknown = await handler.execute("load_department_tools", {"department": "hidden"}, context)
        assert unknown.is_error
        result = await handler.execute("load_department_tools", {"department": "hr"}, context)
        assert json.loads(result.content[0]["text"])["skills"] == ["hr_leave_sop"]
        assert names(handler) == {"load_department_tools", "hr_preview_leave"}
        assert handler.can_handle("hr_preview_leave")

        restored = new_handler()
        use = {"type": "tool_use", "id": "load1", "name": "load_department_tools", "input": {"department": "hr"}}
        output = {"type": "tool_result", "tool_use_id": "load1"}
        restored.restore_loaded_departments([
            {"content": [use]}, {"content": [{**output, "is_error": True}]},
        ])
        assert names(restored) == {"load_department_tools"}
        restored.restore_loaded_departments([{"content": [use]}, {"content": [output]}])
        assert names(restored) == names(handler)

        monkeypatch.setenv("AVATAR2_LAZY_TOOLS", "0")
        assert names(new_handler()) == {"hr_preview_leave"}

    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(scenario())
    finally:
        loop.close()
