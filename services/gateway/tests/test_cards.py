from __future__ import annotations

import pytest

from services.gateway import gateway
from services.gateway.plugin_loader import load_plugins
from services.gateway.plugins import build_catalog
from test_gateway import CHAT, HEADERS, USER, bound


def call(client, tool, arguments):
    response = client.post(
        "/internal/tools/call", headers=HEADERS,
        json={"name": tool, "arguments": arguments, "user_id": USER, "chat_id": CHAT},
    )
    assert response.status_code == 200, response.text
    return response.json()


def card(client, operation, action, user=USER, chat=CHAT):
    return client.post(
        f"/internal/cards/{chat}/{operation}/{action}", headers=HEADERS, json={"user_id": user},
    )


@pytest.fixture
def configured_catalog(monkeypatch):
    monkeypatch.setenv("AVATAR2_PLUGINS", "hr,sample")
    monkeypatch.setattr(gateway, "CATALOG", build_catalog(load_plugins()))


def test_sample_card(configured_catalog, bound):
    draft = call(bound, "sample_prepare", {})
    operation = draft["operationId"]
    assert draft["uiCard"] == {
        "operationId": operation, "department": "sample", "action": "prepare",
        "guidance": "请核对示例动作卡。",
    }
    described = bound.post(
        "/internal/adapters/sample/prepare/describe", headers=HEADERS,
        json={"operationId": operation, "user_id": USER, "chatId": CHAT},
    )
    assert described.status_code == 200, described.text
    assert described.json()["operationId"] == operation
    status = card(bound, operation, "status")
    assert status.status_code == 200, status.text
    assert status.json() == {"operationId": operation, "status": "prepared"}
    assert card(bound, operation, "status", user="3" * 26).status_code == 403
    assert card(bound, operation, "status", chat="4" * 26).status_code == 403
    assert card(bound, operation, "confirm").status_code == 404
    assert card(bound, "unknown_abc", "status").status_code == 404


@pytest.mark.parametrize("legacy", [False, True])
def test_hr_card(configured_catalog, bound, monkeypatch, legacy):
    seen = []

    async def fake_invoke(self, action, arguments, key, session, request_id):
        seen.append((action, session, request_id))
        if action == "request_leave":
            return {"data": {"request": {"id": "leave_test"}}}
        assert action == "list_my_requests"
        return {"data": {"requests": [{"id": "leave_test", "status": "approved"}]}}

    monkeypatch.setattr(gateway.HrBridge, "invoke", fake_invoke)
    fields = {"startDate": "2026-12-08", "endDate": "2026-12-08", "leaveType": "annual", "reason": "test"}
    draft = call(bound, "hr_preview_leave", fields)
    operation = draft["operationId"]
    assert draft["type"] == "leave_preview"
    assert draft["action"] == "request_leave"
    assert draft["input"] == fields
    assert draft["status"] == "pending"
    assert draft["leaveId"] is None
    assert draft["uiCard"]["operationId"] == operation
    assert draft["uiCard"]["department"] == "hr"
    assert draft["uiCard"]["action"] == "leave"
    assert draft["uiCard"]["guidance"]
    if legacy:
        with bound.app.state.store.open() as db:
            db.execute("DELETE FROM action_operations WHERE operation_id=?", (operation,))
    confirmation = card(bound, operation, "confirm")
    assert confirmation.status_code == 200, confirmation.text
    assert confirmation.json()["leaveId"] == "leave_test"
    assert card(bound, operation, "confirm").json() == confirmation.json()
    status = card(bound, operation, "status")
    assert status.status_code == 200, status.text
    assert status.json()["hrStatus"] == "approved"
    assert [item[0] for item in seen] == ["request_leave", "list_my_requests"]
    assert seen[0][1:] == (CHAT, operation)


def test_plugin_loading(monkeypatch):
    monkeypatch.delenv("AVATAR2_PLUGINS", raising=False)
    monkeypatch.delenv("AVATAR2_ENABLE_TEST_PLUGIN", raising=False)
    monkeypatch.delenv("AVATAR2_ENABLE_SAMPLE_PLUGIN", raising=False)
    assert [plugin.id for plugin in load_plugins()] == ["hr"]
    monkeypatch.setenv("AVATAR2_PLUGINS", "sample")
    monkeypatch.setenv("AVATAR2_ENABLE_TEST_PLUGIN", "1")
    monkeypatch.setenv("AVATAR2_ENABLE_SAMPLE_PLUGIN", "1")
    assert [plugin.id for plugin in load_plugins()] == ["sample", "testkit"]
