from __future__ import annotations

import asyncio
import re

import pytest

from services.gateway import gateway, workflow_hr_leave
from services.gateway.plugins import ActionContext, ActionError
from services.gateway.workflows import StepOutcome, WorkflowDefinition, WorkflowEngine, WorkflowStep
from test_gateway import CHAT, HEADERS, USER, bound

RUNS = "/internal/workflows/runs"
OTHER = "3" * 26
FIELDS = {
    "startDate": "2027-01-04", "endDate": "2027-01-06", "leaveType": "sick", "reason": "就诊休养",
}
DETAILS = {"medicalProof": "已取得二级医院诊断证明", "handover": "值班交接给同组同事"}


@pytest.fixture
def hr(bound, monkeypatch):
    requests, called = [], []

    async def invoke(self, action, args, key, session, request_id):
        called.append((action, request_id))
        if action == "list_my_requests":
            assert re.fullmatch(r"srq_[A-Za-z0-9_-]{16}", request_id)
            return {"data": {"requests": requests.copy()}}
        assert action == "request_leave"
        assert args.keys() == FIELDS.keys()
        assert session == CHAT
        return {"data": {"request": {"id": "leave_example"}}}

    monkeypatch.setattr(gateway.HrBridge, "invoke", invoke)
    return requests, called


def submit(client, path, payload):
    response = client.post(path, headers=HEADERS, json={"user_id": USER, **payload})
    assert response.status_code == 200, response.text
    return response.json()


def start(client, inputs):
    return submit(client, RUNS, {"chat_id": CHAT, "workflowId": "hr.leave_compliance", "input": inputs})


def resume(client, run, **payload):
    return submit(client, f"{RUNS}/{run['runId']}/resume", payload)


def drafts(client):
    with client.app.state.store.open() as db:
        return db.execute("SELECT id FROM leave_confirmations ORDER BY rowid").fetchall()


def test_hr_input_confirmation_and_resume(bound, hr):
    initial = start(bound, FIELDS)
    assert initial["status"] == "waiting_input" and initial["currentStep"] == 0
    assert set(initial["missingFields"]) == {"medicalProof", "handover"}
    assert "医院证明说明" in initial["prompt"] and "工作交接说明" in initial["prompt"]
    assert not hr[1] and not drafts(bound)

    prepared = resume(bound, initial, patch=DETAILS)
    assert prepared["status"] == "waiting_confirmation"
    assert [step["status"] for step in prepared["steps"]] == [
        "completed", "completed", "waiting_confirmation", "pending",
    ]
    operation = prepared["uiCard"]["operationId"]
    assert prepared["operationId"] == operation
    assert len(drafts(bound)) == 1
    response = bound.get(f"{RUNS}/{initial['runId']}", headers=HEADERS, params={"user_id": USER})
    assert response.status_code == 200 and response.json() == prepared

    waiting = resume(bound, prepared, patch={"leaveId": "forged"})
    assert waiting["status"] == "waiting_confirmation" and waiting["currentStep"] == 3
    confirm = bound.post(
        f"/internal/cards/{CHAT}/{operation}/confirm", headers=HEADERS, json={"user_id": USER},
    )
    assert confirm.status_code == 200, confirm.text
    finished = resume(bound, waiting)
    assert finished["status"] == "completed" and finished["currentStep"] is None
    assert finished["steps"][3]["output"] == {"leaveId": "leave_example"}
    assert resume(bound, finished) == finished
    assert [action for action, _ in hr[1]] == ["list_my_requests", "request_leave"]


def test_history_conflict_prevents_draft_and_corrected_dates_continue(bound, hr):
    hr[0].append({
        "id": "leave_overlap", "status": "approved", "startDate": "2027-01-06", "endDate": "2027-01-08",
    })
    blocked = start(bound, {**FIELDS, **DETAILS})
    assert blocked["status"] == "waiting_input" and blocked["currentStep"] == 1
    assert "leave_overlap" in blocked["prompt"] and "2027-01-08" in blocked["prompt"]
    assert blocked["steps"][2]["attempts"] == 0
    assert not drafts(bound)
    corrected = resume(bound, blocked, patch={"startDate": "2027-01-09", "endDate": "2027-01-10"})
    assert corrected["status"] == "waiting_confirmation"
    assert corrected["steps"][1]["output"]["startDate"] == "2027-01-09"
    assert len(drafts(bound)) == 1
    assert hr[1][0] == hr[1][1]


def test_failed_draft_retries_after_engine_reconstruction(bound, hr, monkeypatch):
    original = workflow_hr_leave.hr_preview
    calls = []

    async def flaky(*args, **kwargs):
        draft = await original(*args, **kwargs)
        calls.append((kwargs["turn_id"], draft["operationId"]))
        if len(calls) == 1:
            raise ActionError("temporary_failure", "临时错误")
        return draft

    monkeypatch.setattr(workflow_hr_leave, "hr_preview", flaky)
    failed = start(bound, {**FIELDS, **DETAILS})
    assert failed["status"] == "failed" and failed["currentStep"] == 2
    assert failed["steps"][2]["errorCode"] == "temporary_failure"
    assert len(drafts(bound)) == 1

    bound.app.state.workflows = WorkflowEngine(bound.app.state.store, (workflow_hr_leave.HR_LEAVE_WORKFLOW,))
    ready = resume(bound, failed, patch={"startDate": "2027-01-25"})
    assert ready["status"] == "waiting_confirmation"
    assert [step["attempts"] for step in ready["steps"]] == [1, 1, 2, 0]
    assert len(hr[1]) == 1
    assert calls[0] == calls[1]
    assert len(drafts(bound)) == 1
    assert ready["steps"][1]["output"]["startDate"] == FIELDS["startDate"]


def test_waiting_input_rebuild_and_owner_chat_is_used_when_omitted(bound, hr):
    initial = start(bound, FIELDS)
    bound.app.state.workflows = WorkflowEngine(bound.app.state.store, (workflow_hr_leave.HR_LEAVE_WORKFLOW,))
    prepared = resume(bound, initial, patch=DETAILS)
    assert prepared["status"] == "waiting_confirmation" and prepared["chatId"] == CHAT
    assert len(drafts(bound)) == 1


def test_dynamic_plan_pauses_and_records_three_outputs(bound):
    run = submit(bound, RUNS, {"chat_id": CHAT, "title": "整理资料", "steps": [
        {"id": "collect", "title": "收集资料"},
        {"id": "outline", "title": "整理大纲"},
        {"id": "draft", "title": "撰写文稿"},
    ]})
    assert run["mode"] == "dynamic" and run["status"] == "pending"
    run = resume(bound, run, pause={"type": "input", "prompt": "缺资料来源", "missingFields": ["source"]})
    assert run["status"] == "waiting_input" and run["missingFields"] == ["source"]
    run = resume(bound, run, patch={"source": "内部文档"}, stepOutput={"sources": 2})
    assert run["steps"][0]["output"] == {"sources": 2}
    run = resume(bound, run, advance=True, expectedStepIndex=0)
    assert run["currentStep"] == 1 and run["steps"][0]["output"] == {"sources": 2}
    stale = bound.post(f"{RUNS}/{run['runId']}/resume", headers=HEADERS, json={
        "user_id": USER, "advance": True, "expectedStepIndex": 0,
    })
    assert stale.status_code == 409
    run = resume(bound, run, advance=True, stepOutput=["提要", "正文"], expectedStepIndex=1)
    run = resume(bound, run, advance=True, stepOutput=None, expectedStepIndex=2)
    assert run["status"] == "completed"
    assert [step["output"] for step in run["steps"]] == [{"sources": 2}, ["提要", "正文"], None]
    assert all(step["status"] == "completed" for step in run["steps"])


def test_ownership_service_auth_and_unbound_creation(bound):
    run = start(bound, FIELDS)
    path = f"{RUNS}/{run['runId']}"
    for params in [{"user_id": OTHER}, {"user_id": USER, "chat_id": OTHER}]:
        response = bound.get(path, headers=HEADERS, params=params)
        assert response.status_code == 403
        response = bound.post(path + "/resume", headers=HEADERS, json=params)
        assert response.status_code == 403
        assert response.json()["detail"]["errorCode"] == "forbidden"
    assert bound.get(path, params={"user_id": USER}).status_code == 401
    assert bound.post(path + "/resume", json={"user_id": USER}).status_code == 401
    assert bound.post(RUNS, json={}).status_code == 401
    other = bound.post(RUNS, headers=HEADERS, json={
        "user_id": OTHER, "chat_id": CHAT, "workflowId": "hr.leave_compliance",
    })
    assert other.status_code == 403


def test_two_engines_cannot_claim_same_step_and_expired_claim_recovers(bound):
    async def exercise():
        released, started = asyncio.Event(), asyncio.Event()
        calls = []
        stamp = 1000

        async def handler(ctx):
            calls.append(ctx.idempotency_key)
            started.set()
            if len(calls) == 1:
                await released.wait()
            return StepOutcome.done({"ok": True})

        definition = WorkflowDefinition("demo.flow", "demo", "示例", (WorkflowStep("one", "阶段", handler),))
        store = bound.app.state.store
        first = WorkflowEngine(store, (definition,), clock=lambda: stamp)
        second = WorkflowEngine(store, (definition,), clock=lambda: stamp)
        context = ActionContext(None, store, USER, "", CHAT)
        active = asyncio.create_task(first.start(context, workflow_id=definition.id))
        await started.wait()
        with store.open() as db:
            run_id = db.execute("SELECT run_id FROM workflow_runs").fetchone()["run_id"]
        with pytest.raises(ActionError, match="正在执行"):
            await second.resume(run_id, USER, {}, action=context)
        assert len(calls) == 1
        # Simulate a stale record left behind by an interrupted process.
        stamp += first.lease_ms + 1
        recovered = await second.resume(run_id, USER, {}, action=context)
        released.set()
        assert recovered["status"] == "completed"
        assert calls[0] == calls[1]
        assert recovered["steps"][0]["attempts"] == 2
        with pytest.raises(ActionError, match="其他执行者"):
            await active

    asyncio.run(exercise())

