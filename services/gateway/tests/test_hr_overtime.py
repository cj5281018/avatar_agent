from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from hr_service import app as hr_app, personal
from hr_service.db import now, set_setting
from hr_service.protocol import VERSION
from services.gateway import gateway
from test_gateway import CHAT, HEADERS, USER, bound

FIELDS = {"workDate": "2027-01-09", "hours": 8, "overtimeType": "rest_day",
          "compensation": "compensatory", "reason": "支持周末上线"}
DOCUMENTS = Path(__file__).resolve().parents[3] / "source-documents"


@pytest.fixture
def hr(tmp_path, monkeypatch):
    def identity(_store, handle, *args, **kwargs):
        return {"handle": handle, "displayName": handle, "role": "admin" if handle == "admin" else "member"}

    monkeypatch.setattr(hr_app, "authenticate", identity)
    with TestClient(hr_app.create_app(tmp_path / "overtime-hr")) as client:
        yield client


def body(actor, action, params, key):
    return {"protocolVersion": VERSION, "requestId": key, "action": action, "input": params, "userKey": actor}


def hr_call(client, actor, action, params=None, key="req_test"):
    return client.post("/avatar", json=body(actor, action, params or {}, key))


def data(response):
    assert response.status_code == 200, response.text
    return response.json()["data"]


def tool(client, name, args):
    return client.post("/internal/tools/call", headers=HEADERS, json={
        "user_id": USER, "chat_id": CHAT, "name": name, "arguments": args,
    })


def card(client, operation, action, chat=CHAT):
    return client.post(f"/internal/cards/{chat}/{operation}/{action}", headers=HEADERS, json={"user_id": USER})


def test_statutory_overtime_cannot_be_replaced_by_time_off(hr, bound):
    invalid = {**FIELDS, "overtimeType": "statutory_holiday"}
    for result in [hr_call(hr, "marco", "request_overtime", invalid), tool(bound, "hr_preview_overtime", invalid)]:
        assert result.status_code == 400
        message = result.json().get("message") or result.json()["detail"]["message"]
        assert "《工资支付暂行规定》第十三条" in message and "300%" in message
    assert data(hr_call(hr, "marco", "list_my_overtime"))["requests"] == []


@pytest.mark.parametrize("changes", [
    {"hours": True}, {"hours": 0.49}, {"hours": 16.01}, {"workDate": "2027-02-29"}, {"reason": " "},
])
def test_invalid_overtime_input(hr, changes):
    assert hr_call(hr, "marco", "request_overtime", {**FIELDS, **changes}).status_code == 400


def test_draft_confirmation_approval_credit_and_leave_submission(bound, hr, monkeypatch):
    requests = []
    lost_ack = True

    async def invoke(self, action, arguments, key, session, request_id):
        nonlocal lost_ack
        requests.append(action)
        transport = httpx.ASGITransport(app=hr.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://hr.test") as client:
            response = await client.post("/avatar", json=body("marco", action, arguments, request_id))
        if action == "request_overtime" and lost_ack:
            lost_ack = False
            assert response.status_code == 200
            raise HTTPException(502, "simulated lost acknowledgement")
        if response.is_error:
            raise HTTPException(response.status_code, response.json()["message"])
        return response.json()

    monkeypatch.setattr(gateway.HrBridge, "invoke", invoke)
    leave = {"startDate": "2027-02-01", "endDate": "2027-02-03", "leaveType": "compensatory", "reason": "使用调休"}
    assert hr_call(hr, "marco", "request_leave", leave, "leave-key").status_code == 409
    draft = tool(bound, "hr_preview_overtime", FIELDS)
    assert draft.status_code == 200, draft.text
    operation = draft.json()["uiCard"]["operationId"]
    assert operation.startswith("oop_") and not requests
    describe = bound.post("/internal/adapters/hr/preview_overtime/describe", headers=HEADERS, json={
        "user_id": USER, "chatId": CHAT, "operationId": operation,
    })
    assert describe.status_code == 200 and "confirm" in describe.json()["allowed"]
    assert card(bound, operation, "confirm", "3" * 26).status_code == 403
    assert card(bound, operation, "confirm").status_code == 502
    submitted = card(bound, operation, "confirm")
    assert submitted.status_code == 200, submitted.text
    assert card(bound, operation, "confirm").json() == submitted.json()
    overtime_id = submitted.json()["overtimeId"]
    assert requests == ["request_overtime", "request_overtime"]
    assert len(data(hr_call(hr, "marco", "list_my_overtime"))["requests"]) == 1
    assert data(hr_call(hr, "marco", "get_leave_balance"))["balance"]["compensatoryAvailable"] == 2
    params = {"requestId": overtime_id, "decision": "approve"}
    assert hr_call(hr, "bob", "review_overtime", params).status_code == 403
    assert data(hr_call(hr, "bob", "list_pending_overtime"))["requests"] == []
    assert data(hr_call(hr, "admin", "list_pending_overtime"))["requests"][0]["id"] == overtime_id

    def approve(_):
        return data(hr_call(hr, "admin", "review_overtime", params))["decisionApplied"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert list(pool.map(approve, range(3))).count(True) == 1
    assert data(hr_call(hr, "marco", "get_leave_balance"))["balance"]["compensatoryAvailable"] == 3
    assert card(bound, operation, "status").json()["hrStatus"] == "approved"
    listing = tool(bound, "hr_list_my_overtime", {})
    assert listing.status_code == 200 and listing.json()["requests"][0]["status"] == "approved"
    assert data(hr_call(hr, "marco", "request_leave", leave, "leave-key"))["request"]["status"] == "pending"
    assert data(hr_call(hr, "marco", "get_leave_balance"))["balance"]["compensatoryAvailable"] == 0


def test_no_credit_for_rejection_or_pay_and_changed_replay_rejected(hr):
    for key, fields, decision in [
        ("rejected", FIELDS, "reject"),
        ("pay", {**FIELDS, "overtimeType": "statutory_holiday", "compensation": "pay"}, "approve"),
    ]:
        row = data(hr_call(hr, "marco", "request_overtime", fields, key))["request"]
        assert hr_call(hr, "marco", "request_overtime", {**fields, "hours": 4}, key).status_code == 409
        assert data(hr_call(hr, "admin", "review_overtime", {
            "requestId": row["id"], "decision": decision,
        }))["decisionApplied"]
    assert data(hr_call(hr, "marco", "get_leave_balance"))["balance"]["compensatoryTotal"] == 2


def test_personal_overtime_form_enforces_binding_csrf_and_assignment(hr, monkeypatch):
    monkeypatch.setattr(personal, "_revalidate", lambda _record: None)
    row = data(hr_call(hr, "marco", "request_overtime", FIELDS))["request"]
    path = f"/web/overtime/{row['id']}/review"
    for actor in ("marco", "bob", "admin"):
        token = "session-" + actor
        with hr.app.state.store.connection(write=True) as db:
            set_setting(db, personal._session_key(token), json.dumps({
                "handle": actor, "user_id": actor, "csrf": actor + "-csrf",
                "displayName": actor, "expiresAt": now() + 60000,
            }))
        hr.cookies.set(personal.COOKIE, token)
        if actor == "marco":
            assert row["id"] in hr.get("/web/me?tab=overtime").text
        elif actor == "bob":
            assert row["id"] not in hr.get("/web/approvals").text
            assert hr.post(path, data={"csrf": actor + "-csrf", "decision": "approve"}).status_code == 403
        else:
            page = hr.get("/web/approvals").text
            assert path in page and "同意" in page and "拒绝" in page
            assert hr.post(path, data={"csrf": "wrong", "decision": "approve"}).status_code == 403
            assert hr.post(path, data={"csrf": actor + "-csrf", "decision": "approve"},
                           follow_redirects=False).status_code == 303
    assert data(hr_call(hr, "marco", "get_leave_balance"))["balance"]["compensatoryTotal"] == 3


def test_public_regulation_corpus_contains_source_and_articles():
    expected = {
        "中华人民共和国劳动法（工作时间与休息休假节选）.md":
            ("samr.gov.cn", "第三十六条", "第三十八条", "第四十一条", "第四十三条", "第四十四条"),
        "工资支付暂行规定（加班与补休条款节选）.md":
            ("mohrss.gov.cn", "第十三条", "150％", "200％", "300％", "同等时间"),
        "企业职工患病或非因工负伤医疗期规定（劳部发1994-479号）.md":
            ("mohrss.gov.cn", "第二条", "第三条", "第四条", "三十个月内累计病休"),
    }
    for filename, terms in expected.items():
        content = (DOCUMENTS / filename).read_text(encoding="utf-8")
        for term in terms:
            assert term in content


def test_portal_balance_tabs_and_leave_actions(hr, monkeypatch):
    monkeypatch.setattr(personal, "_revalidate", lambda _record: {})
    monkeypatch.setenv("APP_URL", "http://localhost:8310")
    year = date.today().year
    sick = data(hr_call(hr, "marco", "request_leave", {
        "startDate": f"{year - 1}-12-31", "endDate": f"{year}-01-02",
        "leaveType": "sick", "reason": "跨年病假",
    }, "sick"))["request"]
    data(hr_call(hr, "admin", "review_leave", {"requestId": sick["id"], "decision": "approve"}))
    assert data(hr_call(hr, "marco", "get_leave_balance"))["balance"]["sickUsed"] == 3

    def create_leave(key, day):
        return data(hr_call(hr, "marco", "request_leave", {
            "startDate": f"{year}-02-{day}", "endDate": f"{year}-02-{day}",
            "leaveType": "annual", "reason": "年假",
        }, key))["request"]["id"]

    def sign_in(actor):
        with hr.app.state.store.connection(write=True) as db:
            set_setting(db, personal._session_key(actor), json.dumps({
                "handle": actor, "user_id": actor, "csrf": actor + "-csrf",
                "displayName": actor, "expiresAt": now() + 60000,
            }))
        hr.cookies.set(personal.COOKIE, actor)

    cancel_id = create_leave("cancel", "02")
    review_id = create_leave("review", "03")
    sign_in("marco")
    view = hr.get("/web/me").text
    assert "HR 员工自助门户" in view and "待我审批" not in view
    assert 'href="http://localhost:8310"' in view and "待审批占用 2 天" in view
    assert "本年病假累计</h2><p><strong>2</strong>" in view
    assert hr.get("/web/approvals", follow_redirects=False).status_code == 303
    cancel_path = f"/web/request/{cancel_id}/cancel"
    assert hr.post(cancel_path, data={"csrf": "bad"}).status_code == 403
    assert hr.post(cancel_path, data={"csrf": "marco-csrf"}, follow_redirects=False).status_code == 303
    assert "待审批占用 1 天" in hr.get("/web/me").text

    sign_in("admin")
    view = hr.get("/web/approvals").text
    assert "HR 假勤与审批门户" in view and '待我审批 <span class="badge">1</span>' in view
    assert hr.post(f"/web/approvals/{review_id}/approve", data={
        "csrf": "admin-csrf", "decision": "reject", "note": "审批备注",
    }, follow_redirects=False).status_code == 303
    assert '待我审批 <span class="badge">0</span>' in hr.get("/web/approvals").text
    row = next(row for row in data(hr_call(hr, "marco", "list_my_requests"))["requests"]
               if row["id"] == review_id)
    assert row["status"] == "rejected" and row["approvals"][0]["note"] == "审批备注"
