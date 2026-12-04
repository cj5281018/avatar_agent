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
            return httpx.Response(200, json={"tools": {"test": {"department": "example"}}})
        args = json.loads(request.content)["arguments"]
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
            assert requests.count("/internal/catalog") == 1
            now[0] += 6
            assert await handler_type.discover("user")
            assert requests.count("/internal/catalog") == 2
            assert requests.count("/internal/tools/list") == 3
            context = SimpleNamespace(user_id="user", chat_id="chat")
            for guidance in ("Review this example", None):
                args = {"guidance": guidance} if guidance else {}
                result = await first.execute("test", args, context)
                data = json.loads(result.content[0]["text"])
                assert data["responseGuidance"] == (
                    guidance or "请提示用户核对业务确认卡并手动确认。不要声称操作已经提交。"
                )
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
