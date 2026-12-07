from __future__ import annotations

import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest

from services.gateway import gateway
from services.gateway.plugins import (
    ActionContext, ActionError, CatalogError, DepartmentPlugin,
    PluginAction, build_catalog,
)

USER = "1" * 26
CHAT = "2" * 26
HEADERS = {"Authorization": "Bearer test-token"}


def plugin(*actions, department="test"):
    return DepartmentPlugin(department, "Test", "1", actions)


def action(handler, policy="read"):
    return PluginAction("action", "test_tool", "Test action", {"type": "object"}, handler, policy)


@pytest.mark.parametrize("case", ["department", "action", "tool", "policy", "handler"])
def test_reject_plugin_atomically(case):
    good = action(AsyncMock())
    first = plugin(replace(good, tool="existing_tool"), department="existing")
    second = replace(good, id="other", tool="other_tool")
    rejected = {
        "department": plugin(good, department="existing"),
        "action": plugin(good, replace(second, id=good.id)),
        "tool": plugin(good, replace(second, tool="existing_tool")),
        "policy": plugin(good, replace(second, policy="unknown")),
        "handler": plugin(good, replace(second, handler=None)),
    }[case]
    with pytest.raises(CatalogError):
        build_catalog([first, rejected])
    catalog = build_catalog([first])
    with pytest.raises(CatalogError):
        catalog.add(rejected)
    assert catalog.plugins == {"existing": first}
    assert catalog.route("existing_tool") == (first, first.actions[0])
    assert catalog.route(good.tool) is None
    assert catalog.route(second.tool) is None


@pytest.mark.parametrize(
    "name,args,policy,code",
    [
        ("missing", {}, "read", "unknown_tool"),
        ("test_tool", [], "read", "invalid_arguments"),
        ("test_tool", {}, "write", "approval_required"),
        ("test_tool", {}, "read", "tool_error"),
    ],
)
def test_dispatch_errors(monkeypatch, name, args, policy, code):
    handler = AsyncMock(side_effect=ValueError("private exception detail"))
    monkeypatch.setattr(gateway, "CATALOG", build_catalog([plugin(action(handler, policy))]))
    loop = asyncio.new_event_loop()
    try:
        with pytest.raises(ActionError) as raised:
            loop.run_until_complete(gateway.execute_action(ActionContext(None, None, USER, "key"), name, args))
    finally:
        loop.close()
    assert raised.value.code == code
    if code == "tool_error":
        handler.assert_awaited_once()
        assert "private exception detail" not in raised.value.message
    else:
        handler.assert_not_called()


def tool_body(arguments):
    return {"user_id": USER, "chat_id": CHAT, "name": "test_tool", "arguments": arguments}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
@pytest.mark.parametrize("path", ["/internal/tools/list", "/internal/tools/call", "/internal/catalog"])
def test_service_credentials(client, headers, path):
    if path.endswith("/catalog"):
        response = client.get(path, headers=headers)
    else:
        body = tool_body({}) if path.endswith("/call") else {"user_id": USER}
        response = client.post(path, headers=headers, json=body)
    assert response.status_code == 401


def test_unbound_employee(client):
    response = client.post("/internal/tools/call", headers=HEADERS, json=tool_body({}))
    assert response.status_code == 403


@pytest.fixture
def bound(client):
    from avatar_service.db import now

    with client.app.state.store.open() as db:
        db.execute(
            "INSERT INTO users(id,handle,name,role,salt,password_hash) VALUES(?,?,?,?,?,?)",
            ("employee", "test_employee", "Employee", "employee", "", ""),
        )
    bindings = client.app.state.bindings
    bindings.assign(USER, "test_employee")
    bindings.renew(USER)
    return client


def test_arguments_do_not_override_context(bound, monkeypatch):
    async def handler(ctx, arguments):
        return {"user_id": ctx.user_id, "chat_id": ctx.chat_id, "employee": ctx.employee["id"]}

    monkeypatch.setattr(gateway, "CATALOG", build_catalog([plugin(action(handler))]))
    response = bound.post(
        "/internal/tools/call", headers=HEADERS,
        json=tool_body({"user_id": "attacker", "chat_id": "other", "employee": "other"}),
    )
    assert response.status_code == 200
    assert response.json() == {"user_id": USER, "chat_id": CHAT, "employee": "employee"}


@pytest.mark.parametrize("field", ["user_id", "chatId"])
def test_describe_rejects_mismatched_owner(client, field):
    gateway._record_operation(client.app.state.store, "operation", "test", "action", USER, CHAT)
    body = {"operationId": "operation", "user_id": USER, "chatId": CHAT}
    body[field] = "other"
    response = client.post("/internal/adapters/test/action/describe", headers=HEADERS, json=body)
    assert response.status_code == 403


@pytest.fixture
def ticket(bound):
    response = bound.post(
        "/internal/hr/web-ticket", headers=HEADERS, json={"user_id": USER, "target": "me"},
    )
    assert response.status_code == 200
    return response.json()["ticket"]


def consume(client, ticket):
    return client.post("/internal/hr/ticket/consume", headers=HEADERS, json={"ticket": ticket})


def test_ticket_is_single_use(bound, ticket):
    assert consume(bound, ticket).status_code == 200
    assert consume(bound, ticket).status_code == 410


@pytest.mark.parametrize("change,status", [("renew", 409), ("unlink", 403)])
def test_binding_changes_invalidate_ticket(bound, ticket, change, status):
    getattr(bound.app.state.bindings, change)(USER)
    assert consume(bound, ticket).status_code == status


def test_employee_ensure_keeps_valid_ticket_and_refreshes_expired_binding(bound, ticket):
    path = "/internal/bindings/ensure"
    body = {"user_id": USER}
    bindings = bound.app.state.bindings
    version = bindings.current_version(USER)
    assert bound.post(path, json=body).status_code == 401
    assert bound.post(path, headers=HEADERS, json={"user_id": "3" * 26}).status_code == 403
    assert bound.post(path, headers=HEADERS, json=body).status_code == 200
    assert bindings.current_version(USER) == version
    assert consume(bound, ticket).status_code == 200
    with bound.app.state.store.open() as db:
        db.execute("UPDATE logins SET expires_at=0 WHERE user_id='employee'")
    assert bound.post(path, headers=HEADERS, json=body).status_code == 200
    assert bindings.current_version(USER) != version
    assert bound.post("/internal/tools/list", headers=HEADERS, json=body).status_code == 200
