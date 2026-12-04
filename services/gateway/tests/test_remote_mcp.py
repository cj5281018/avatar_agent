from __future__ import annotations

import asyncio
import json
import time
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.testclient import TestClient

from services.gateway import gateway
from services.gateway.plugins import ActionError, CatalogError, PluginSkill, build_catalog
from services.gateway.plugins_hr import HR_PLUGIN
from services.gateway.remote_mcp import CircuitBreaker, UpstreamFault
from test_gateway import CHAT, HEADERS, USER

REMOTE = "/internal/plugins/remote"
CONFIG = {"id": "finance", "displayName": "财务", "url": "http://remote.test/mcp"}
TOKEN = "finance-test-bearer"


@pytest.fixture
def department():
    app = FastAPI()
    state = SimpleNamespace(
        tools=["lookup", "finance_pay"], prompts=True, calls=[], methods=[], mode="ok", tick=0,
    )

    @app.post("/mcp")
    async def rpc(request: Request):
        payload = await request.json()
        method = payload["method"]
        state.methods.append(method)
        envelope = {"jsonrpc": "2.0", "id": payload.get("id")}
        if state.mode == "offline":
            return Response(status_code=503)
        if method != "initialize":
            assert request.headers["Mcp-Session-Id"] == "demo-session"
            assert request.headers["MCP-Protocol-Version"] == "2025-06-18"
        if method == "initialize":
            assert payload["params"]["capabilities"] == {}
            assert request.headers["accept"] == "application/json, text/event-stream"
            return JSONResponse({**envelope, "result": {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}, "prompts": {}},
                "serverInfo": {"name": "finance", "version": "1"},
            }}, headers={"Mcp-Session-Id": "demo-session"})
        if method == "notifications/initialized":
            assert "id" not in payload
            return Response(status_code=202)
        if method == "tools/list":
            tools = [{"name": name, "inputSchema": {"type": "object"}} for name in state.tools]
            if not payload["params"].get("cursor"):
                result = {"tools": tools[:1], "nextCursor": "next"}
            else:
                result = {"tools": tools[1:]}
        elif method == "prompts/list":
            if not state.prompts:
                return {**envelope, "error": {"code": -32601, "message": "Method not found"}}
            result = {"prompts": [{"name": "sop", "title": "报销流程"}]}
        elif method == "prompts/get":
            assert payload["params"] == {"name": "sop"}
            result = {"messages": [
                {"role": "user", "content": {"type": "text", "text": "核对报销单。"}},
            ]}
        elif method == "tools/call":
            state.calls.append((dict(request.headers), payload["params"]))
            if state.mode == "timeout":
                await asyncio.sleep(2)
            if state.mode == "503":
                return Response(status_code=503)
            if state.mode == "400":
                return Response("secret debug details", status_code=400)
            if state.mode == "rpc_error":
                return {**envelope, "error": {
                    "code": -32602, "message": "secret debug details",
                    "data": {"errorCode": "invalid_receipt", "secret": TOKEN},
                }}
            if state.mode == "tool_error":
                result = {"isError": True, "structuredContent": {"errorCode": "denied"},
                          "content": [{"type": "text", "text": TOKEN}]}
            else:
                result = {"structuredContent": {"accepted": True}}
        else:
            pytest.fail(f"Unexpected MCP method {method}")
        message = {**envelope, "result": result}
        if method == "tools/call" and state.mode == "sse":
            return StreamingResponse(iter([
                "id: first\ndata:\n\n",
                'data: {"jsonrpc":"2.0","method":"notifications/progress"}\n\n',
                f"data: {json.dumps(message)}\n\n",
            ]), media_type="text/event-stream")
        return message

    return app, state


@pytest.fixture
def make_gateway(monkeypatch, tmp_path, department):
    app, state = department
    monkeypatch.setenv("AVATAR2_INTERNAL_TOKEN", "test-token")
    monkeypatch.setenv("AVATAR2_BINDING_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("AVATAR2_DISCOVERY_TOKEN", "remote-discovery")
    monkeypatch.setattr(gateway, "CATALOG", build_catalog([HR_PLUGIN]))

    async def hr_invoke(self, action, arguments, key, session, request):
        assert action == "list_my_requests"
        return {"data": {"items": []}}

    monkeypatch.setattr(gateway.HrBridge, "invoke", hr_invoke)

    def create():
        return TestClient(gateway.create_app(
            tmp_path, remote_transport=httpx.ASGITransport(app=app), remote_clock=lambda: state.tick,
        ))

    return create


@pytest.fixture
def running(make_gateway):
    with make_gateway() as client:
        with client.app.state.store.open() as db:
            db.execute("INSERT INTO users VALUES (?,?,?,?,?,?)",
                       ("staff", "staff", "示例员工", "employee", "", ""))
        client.app.state.bindings.assign(USER, "staff")
        client.app.state.bindings.renew(USER)
        yield client


def register(client, **options):
    return client.post(REMOTE, headers=HEADERS, json={**CONFIG, **options})


def call(client, name="finance_lookup", arguments=None):
    return client.post("/internal/tools/call", headers=HEADERS, json={
        "user_id": USER, "chat_id": CHAT, "name": name, "arguments": arguments or {},
    })


def mcp(client, method, params=None, token="remote-discovery"):
    return client.post("/mcp", headers={"Authorization": "Bearer " + token},
                       json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).json()["result"]


def names(listing):
    return {item["name"] for item in listing["tools"]}


def status(client):
    return client.get(REMOTE, headers=HEADERS).json()["plugins"][0]["circuitBreaker"]


def test_hot_registration_discovers_tools_and_skill(running, department):
    assert "finance_lookup" not in names(mcp(running, "tools/list"))
    response = register(running, bearerToken=TOKEN)
    assert response.status_code == 200, response.text
    assert response.json()["toolCount"] == 2
    assert response.json()["skillCount"] == 1
    assert TOKEN not in response.text
    with running.app.state.store.open() as db:
        stored = db.execute("SELECT * FROM remote_plugins").fetchone()
        assert TOKEN not in stored["config"] and TOKEN not in stored["bearer_cipher"]
        assert stored["bearer_cipher"]
    catalog = running.get("/internal/catalog", headers=HEADERS).json()
    assert catalog["tools"]["finance_lookup"]["department"] == "finance"
    assert next(skill for skill in catalog["skills"] if skill["id"] == "finance_sop")["instructions"] == "核对报销单。"
    assert "finance_lookup" in names(running.post(
        "/internal/tools/list", headers=HEADERS, json={"user_id": USER},
    ).json())
    assert {"finance_lookup", "finance_pay"} <= names(mcp(running, "tools/list"))
    assert mcp(running, "prompts/list")["prompts"][0]["name"] == "finance_sop"
    assert mcp(running, "prompts/get", {"name": "finance_sop"})["messages"][0]["content"]["text"] == "核对报销单。"
    assert department[1].methods[:3] == ["initialize", "notifications/initialized", "tools/list"]


def test_trusted_identity_and_role_and_write_guard(running, department):
    state = department[1]
    assert register(running, bearerToken=TOKEN, roles=["admin"], toolPolicies={"finance_pay": "write"}).is_success
    assert call(running).json()["detail"]["errorCode"] == "forbidden"
    assert "finance_lookup" not in names(mcp(running, "tools/list"))
    assert not mcp(running, "prompts/list")["prompts"]
    assert not state.calls
    with running.app.state.store.open() as db:
        db.execute("UPDATE users SET role='admin' WHERE id='staff'")
    refused = call(running, "finance_pay")
    assert refused.status_code == 403
    assert refused.json()["detail"]["errorCode"] == "approval_required"
    assert not state.calls
    state.mode = "sse"
    payload = {"user_id": "forged", "role": "forged", "chat_id": "forged", "amount": 12}
    assert call(running, arguments=payload).json() == {"accepted": True}
    headers, params = state.calls[0]
    assert params == {"name": "lookup", "arguments": payload}
    assert all(headers["x-avatar-" + key] == value for key, value in {
        "user-id": USER, "employee-id": "staff", "role": "admin", "chat-id": CHAT,
    }.items())
    assert headers["authorization"] == "Bearer " + TOKEN
    request_id = headers["x-avatar-request-id"]
    assert request_id
    _, token = running.app.state.bindings.credential(USER)
    assert mcp(running, "tools/call", {"name": "finance_lookup"}, token)["content"]
    assert state.calls[1][0]["x-avatar-request-id"] != request_id


def test_remote_failure_isolated_and_half_open_recovers(running, department):
    state = department[1]
    assert register(running, timeoutSec=0.2).is_success
    for mode, expected in [("503", 503), ("timeout", 504), ("503", 503)]:
        state.mode = mode
        failure = call(running)
        assert failure.status_code == expected
    assert status(running)["state"] == "open"
    assert status(running)["failureCount"] == 3
    assert status(running)["openedAt"]
    previous = len(state.methods)
    assert call(running).status_code == 503
    assert len(state.methods) == previous
    assert call(running, "hr_list_my_requests").json() == {"items": []}
    state.tick += 30
    assert status(running)["state"] == "half_open"
    state.mode = "ok"
    assert call(running).is_success
    assert status(running) == {"state": "closed", "failureCount": 0, "openedAt": None}
    state.mode = "400"
    for _ in range(4):
        assert call(running).status_code == 400
    assert status(running)["failureCount"] == 0


@pytest.mark.parametrize("mode,code", [("rpc_error", "invalid_receipt"), ("tool_error", "denied")])
def test_business_errors_are_structured_and_redacted(running, department, mode, code):
    assert register(running, bearerToken=TOKEN).is_success
    department[1].mode = mode
    response = call(running)
    assert response.status_code == 400
    assert response.json()["detail"]["errorCode"] == code
    assert TOKEN not in response.text and "debug" not in response.text
    assert status(running)["failureCount"] == 0


def test_refresh_and_delete_and_preserve_healthy_catalog_on_conflict(running, department):
    state = department[1]
    assert register(running).is_success
    state.tools = ["lookup", "finance_lookup"]
    assert running.post(REMOTE + "/finance/refresh", headers=HEADERS).status_code == 400
    assert register(running, displayName="无效版本").status_code == 400
    saved = running.get(REMOTE, headers=HEADERS).json()["plugins"][0]
    assert saved["displayName"] == "财务"
    assert "finance_pay" in names(mcp(running, "tools/list"))
    state.tools = ["lookup", "export"]
    state.prompts = False
    refreshed = running.post(REMOTE + "/finance/refresh", headers=HEADERS)
    assert refreshed.status_code == 200
    assert refreshed.json()["skillCount"] == 0
    assert "finance_export" in names(mcp(running, "tools/list"))
    assert "finance_pay" not in names(mcp(running, "tools/list"))
    assert running.delete(REMOTE + "/finance", headers=HEADERS).status_code == 204
    assert "finance_export" not in names(mcp(running, "tools/list"))
    assert running.get(REMOTE, headers=HEADERS).json() == {"plugins": []}
    assert register(running, id="hr").status_code == 400
    assert running.delete(REMOTE + "/hr", headers=HEADERS).status_code == 400


def test_services_credentials_and_config_are_validated(running):
    for method, path in [("POST", REMOTE), ("GET", REMOTE),
                         ("POST", REMOTE + "/finance/refresh"), ("DELETE", REMOTE + "/finance")]:
        assert running.request(method, path).status_code == 401
        assert running.request(method, path, headers={"Authorization": "Bearer wrong"}).status_code == 401
    for options in [{"id": "bad id"}, {"url": "file:///x"}, {"url": "http://foo:bar@host/mcp"},
                    {"defaultPolicy": "write"}, {"toolPolicies": {"lookup": "invalid"}}]:
        assert register(running, **options).status_code == 400


def test_restart_restores_config_and_unavailable_department_does_not_block_hr(make_gateway, department):
    state = department[1]
    with make_gateway() as client:
        assert register(client, bearerToken=TOKEN).is_success
    state.mode = "offline"
    with make_gateway() as client:
        assert "hr_list_my_requests" in names(mcp(client, "tools/list"))
        assert "finance_lookup" not in names(mcp(client, "tools/list"))
        assert client.get(REMOTE, headers=HEADERS).json()["plugins"][0]["loaded"] is False
    state.mode = "ok"
    with make_gateway() as client:
        deadline = time.monotonic() + 2
        while "finance_lookup" not in names(mcp(client, "tools/list")):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert TOKEN not in client.get(REMOTE, headers=HEADERS).text


def test_catalog_upsert_does_not_replace_healthy_entry_on_conflict():
    action = HR_PLUGIN.actions[0]
    finance = replace(HR_PLUGIN, id="finance", actions=(replace(action, tool="finance_lookup"),), skills=())
    catalog = build_catalog([HR_PLUGIN, finance])
    for invalid in [
        replace(finance, actions=(action,)),
        replace(finance, skills=(PluginSkill(HR_PLUGIN.skills[0].id, "Title", "", "Body"),)),
    ]:
        with pytest.raises(CatalogError):
            catalog.upsert(invalid)
        assert catalog.route("finance_lookup")[0] is finance


def test_only_one_half_open_probe_and_failed_probe_reopens():
    async def exercise():
        tick = 0
        breaker = CircuitBreaker(1, 5, lambda: tick)
        started, release = asyncio.Event(), asyncio.Event()

        async def failure():
            raise UpstreamFault("upstream_unavailable", "Unavailable", 503)

        with pytest.raises(UpstreamFault):
            await breaker.run(failure)
        tick = 5

        async def probe():
            started.set()
            await release.wait()
            await failure()

        inflight = asyncio.create_task(breaker.run(probe))
        await started.wait()
        with pytest.raises(ActionError, match="熔断"):
            await breaker.run(failure)
        release.set()
        with pytest.raises(UpstreamFault):
            await inflight
        assert breaker.status()["state"] == "open"

    asyncio.run(exercise())

