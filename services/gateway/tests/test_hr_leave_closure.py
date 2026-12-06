from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from hr_service.admin import set_password
from hr_service.app import create_app

from hr_service.db import ServiceError, Store, now
from hr_service.leaves import execute
from services.gateway import gateway
from test_gateway import CHAT, HEADERS, USER, bound

EMPLOYEE = {"handle": "marco", "displayName": "员工", "role": "member"}
ADMIN = {"handle": "admin", "displayName": "管理员", "role": "admin"}


@pytest.fixture
def hr_store(tmp_path):
    return Store(tmp_path / "hr")


def request(store, key, start, end, kind="annual"):
    return execute(store, EMPLOYEE, "request_leave", {
        "startDate": start, "endDate": end, "leaveType": kind, "reason": "测试申请",
    }, key)["request"]


def balance(store):
    result = execute(store, EMPLOYEE, "get_leave_balance", {}, "")
    assert result["employee"]["handle"] == EMPLOYEE["handle"]
    return result["balance"]


def review(store, row, decision="approve"):
    return execute(store, ADMIN, "review_leave", {"requestId": row["id"], "decision": decision}, "review")


def test_balance_submit_cancel_reject_and_approve(hr_store):
    with hr_store.connection() as db:
        assert db.execute("SELECT count(*) FROM leave_balances").fetchone()[0] == 0
    assert balance(hr_store) == {
        "annualTotal": 5, "annualUsed": 0, "annualPending": 0, "annualAvailable": 5,
        "compensatoryTotal": 2, "compensatoryUsed": 0, "compensatoryPending": 0,
        "compensatoryAvailable": 2, "sickUsed": 0,
    }
    annual = request(hr_store, "annual", "2027-01-01", "2027-01-02")
    assert balance(hr_store)["annualPending"] == 2
    assert balance(hr_store)["annualAvailable"] == 3
    execute(hr_store, EMPLOYEE, "cancel_leave", {"requestId": annual["id"]}, "")
    assert balance(hr_store)["annualAvailable"] == 5

    rejected = request(hr_store, "comp-reject", "2027-01-01", "2027-01-02", "compensatory")
    assert balance(hr_store)["compensatoryAvailable"] == 0
    assert review(hr_store, rejected, "reject")["request"]["status"] == "rejected"
    assert balance(hr_store)["compensatoryAvailable"] == 2

    approved = request(hr_store, "annual-approve", "2027-01-01", "2027-01-02")
    comp = request(hr_store, "comp-approve", "2027-01-03", "2027-01-03", "compensatory")
    sick = request(hr_store, "sick-approve", "2027-01-04", "2027-01-06", "sick")
    for row in (approved, comp, sick):
        assert review(hr_store, row)["decisionApplied"] is True
        assert review(hr_store, row)["decisionApplied"] is False
    assert balance(hr_store) == {
        "annualTotal": 5, "annualUsed": 2, "annualPending": 0, "annualAvailable": 3,
        "compensatoryTotal": 2, "compensatoryUsed": 1, "compensatoryPending": 0,
        "compensatoryAvailable": 1, "sickUsed": 3,
    }


@pytest.mark.parametrize(("kind", "prefix", "first_days", "second_days"), [
    ("annual", "annual", 3, 2),
    ("compensatory", "compensatory", 1, 1),
])
def test_multiple_pending_requests_reserve_remaining_balance(hr_store, kind, prefix, first_days, second_days):
    request(hr_store, "first", "2027-02-01", f"2027-02-{first_days:02}", kind)
    request(hr_store, "second", "2027-02-10", f"2027-02-{9 + second_days:02}", kind)
    assert balance(hr_store)[prefix + "Pending"] == first_days + second_days
    with pytest.raises(ServiceError, match="剩余可用 0 天，本次申请 1 天") as caught:
        request(hr_store, "third", "2027-02-20", "2027-02-20", kind)
    assert caught.value.status == 409


def test_concurrent_submissions_cannot_overdraw(hr_store):
    def attempt(day):
        try:
            return request(hr_store, day, day, day, "compensatory")["status"]
        except ServiceError as exc:
            return exc.status

    with ThreadPoolExecutor(max_workers=3) as pool:
        outcomes = list(pool.map(attempt, ("2027-02-01", "2027-02-02", "2027-02-03")))
    assert outcomes.count("pending") == 2 and outcomes.count(409) == 1
    assert balance(hr_store)["compensatoryAvailable"] == 0


def test_overlap_blocks_new_keys_but_not_identical_replay(hr_store):
    row = request(hr_store, "same", "2027-03-03", "2027-03-05")
    for start, end, kind in [("2027-03-05", "2027-03-06", "annual"),
                             ("2027-03-03", "2027-03-05", "annual"),
                             ("2027-03-04", "2027-03-04", "sick")]:
        with pytest.raises(ServiceError, match=row["id"]) as caught:
            request(hr_store, "new", start, end, kind)
        assert caught.value.status == 409
        assert "2027-03-03 至 2027-03-05" in str(caught.value)
    assert request(hr_store, "same", "2027-03-03", "2027-03-05") == row
    with pytest.raises(ServiceError, match="同一 requestId") as caught:
        request(hr_store, "same", "2027-03-03", "2027-03-06")
    assert caught.value.status == 409
    assert review(hr_store, row)["decisionApplied"]
    assert request(hr_store, "same", "2027-03-03", "2027-03-05")["status"] == "approved"
    with pytest.raises(ServiceError, match=row["id"]) as caught:
        request(hr_store, "approved-overlap", "2027-03-05", "2027-03-05", "sick")
    assert caught.value.status == 409


def test_existing_database_backfills_approvals_once(hr_store):
    values = ("legacy", "marco", "员工", "2027-04-01", "2027-04-02", "annual",
              hr_store.seal("历史"), now(), now(), "legacy-key")
    with hr_store.connection(write=True) as db:
        db.execute("DROP TABLE leave_balances")
        db.execute("DELETE FROM settings WHERE key='leave_balances.initialized'")
        db.execute("""INSERT INTO leave_requests
            (id,requester_handle,requester_name,start_date,end_date,leave_type,encrypted_reason,
             created_at,updated_at,request_key,status)
            VALUES (?,?,?,?,?,?,?,?,?,?,'approved')""", values)
    for _ in range(2):
        hr_store = Store(hr_store.path.parent)
        assert balance(hr_store)["annualUsed"] == 2
        assert balance(hr_store)["annualAvailable"] == 3


def test_hr_admin_status_changes_and_delete_preserve_balance(hr_store):
    set_password(hr_store, "demo-test-password")
    row = request(hr_store, "manual", "2027-06-01", "2027-06-02")
    with TestClient(create_app(hr_store.path.parent)) as client:
        login = client.post("/api/admin/login", json={"username": "admin", "password": "demo-test-password"})
        assert login.status_code == 200, login.text
        headers = {"X-HRDaily-CSRF": login.json()["csrf"]}
        path = f"/api/admin/leaves/{row['id']}"
        for status, used, pending in [("approved", 2, 0), ("approved", 2, 0),
                                       ("pending", 0, 2), ("approved", 2, 0)]:
            reply = client.patch(path, json={"status": status}, headers=headers)
            assert reply.status_code == 200, reply.text
            current = balance(hr_store)
            assert (current["annualUsed"], current["annualPending"]) == (used, pending)
        assert client.delete(path, headers=headers).status_code == 200
        assert balance(hr_store)["annualAvailable"] == 5


@pytest.mark.parametrize("role", ["employee", "admin", "manager"])
def test_gateway_hr_read_tools_role_visibility_and_dispatch(bound, hr_store, monkeypatch, role):
    with bound.app.state.store.open() as db:
        db.execute("UPDATE users SET role=? WHERE id='employee'", (role,))
    calls = []
    annual = request(hr_store, "inbox-request", "2027-04-03", "2027-04-03")

    async def invoke(self, action, arguments, key, chat_id, request_id):
        calls.append(action)
        assert arguments == {} and not chat_id and request_id.startswith("srq_")
        caller = EMPLOYEE if action == "get_leave_balance" else ADMIN
        return {"data": execute(hr_store, caller, action, arguments, request_id)}

    monkeypatch.setattr(gateway.HrBridge, "invoke", invoke)
    listing = bound.post("/internal/tools/list", headers=HEADERS, json={"user_id": USER})
    assert listing.status_code == 200
    names = {item["name"] for item in listing.json()["tools"]}
    allowed = role in {"admin", "manager"}
    assert "hr_get_leave_balance" in names
    assert ("hr_list_pending_approvals" in names) == allowed

    def call(name):
        return bound.post("/internal/tools/call", headers=HEADERS, json={
            "user_id": USER, "chat_id": CHAT, "name": name, "arguments": {},
        })

    reply = call("hr_get_leave_balance")
    assert reply.status_code == 200 and reply.json()["balance"]["annualAvailable"] == 4
    reply = call("hr_list_pending_approvals")
    if allowed:
        assert reply.status_code == 200 and reply.json()["requests"][0]["id"] == annual["id"]
        assert calls == ["get_leave_balance", "list_pending_approvals"]
    else:
        assert reply.status_code == 403 and reply.json()["detail"]["errorCode"] == "forbidden"
        assert calls == ["get_leave_balance"]

