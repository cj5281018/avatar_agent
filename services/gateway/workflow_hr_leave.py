"""HR leave compliance example using the gateway's existing HR contracts."""
from __future__ import annotations

from hashlib import sha256

from fastapi import HTTPException

from avatar_service.leave_confirmation import validate_leave, view

from .plugins_hr import hr_preview
from .workflows import StepContext, StepOutcome, WorkflowDefinition, WorkflowStep

FIELDS = {"startDate": "开始日期", "endDate": "结束日期", "leaveType": "假别", "reason": "事由"}
LABELS = {**FIELDS, "medicalProof": "医院证明说明", "handover": "工作交接说明"}


def _required(inputs):
    required = list(FIELDS) + ["handover"]
    if isinstance(inputs.get("leaveType"), str) and inputs["leaveType"].strip() == "sick":
        required.append("medicalProof")
    missing = [key for key in required if not isinstance(inputs.get(key), str) or not inputs[key].strip()]
    if missing:
        return StepOutcome.pause_input("请补充" + "、".join(LABELS[key] for key in missing) + "。", missing)
    try:
        return validate_leave({key: inputs[key] for key in FIELDS})
    except HTTPException as exc:
        return StepOutcome.pause_input(str(exc.detail), list(FIELDS))


async def check_requirements(ctx: StepContext):
    fields = _required(ctx.inputs)
    return fields if isinstance(fields, StepOutcome) else StepOutcome.done(fields)


async def check_history_conflict(ctx: StepContext):
    # A correction made at this pause can change the date range or leave type.
    # Validate the corrected input before checking history or freezing it.
    fields = _required(ctx.inputs)
    if isinstance(fields, StepOutcome):
        return fields
    action = ctx.action
    request_id = "srq_" + sha256(ctx.idempotency_key.encode()).hexdigest()[:16]
    history = await action.bridge.invoke("list_my_requests", {}, action.login_key, "", request_id)
    for row in history["data"]["requests"]:
        if row["status"] not in ("pending", "approved"):
            continue
        start, end = row["startDate"], row["endDate"]
        if fields["startDate"] <= end and start <= fields["endDate"]:
            return StepOutcome.pause_input(
                f"与已有假单 {row['id']}（{start} 至 {end}）重叠，请调整起止日期。",
                ["startDate", "endDate"],
            )
    return StepOutcome.done(fields)


async def draft_leave_card(ctx: StepContext):
    if ctx.checkpoint:
        return StepOutcome.done(ctx.checkpoint)
    fields = ctx.outputs["check_history_conflict"]
    draft = await hr_preview(ctx.action, fields, turn_id=ctx.idempotency_key)
    return StepOutcome.pause_confirm(draft["operationId"], draft["uiCard"])


async def finalize_submission(ctx: StepContext):
    draft = ctx.outputs["draft_leave_card"]
    action = ctx.action
    with action.store.open() as db:
        item = view(action.bridge.confirmations.owned(
            db, action.employee["id"], action.chat_id, draft["operationId"],
        ))
    if not item.get("leaveId"):
        card = draft["uiCard"]
        if item["status"] == "expired":
            card = {**card, "guidance": "此确认卡已过期，请重新发起请假任务。"}
        return StepOutcome.pause_confirm(draft["operationId"], card)
    return StepOutcome.done({"leaveId": item["leaveId"]})


HR_LEAVE_WORKFLOW = WorkflowDefinition(
    "hr.leave_compliance", "hr", "请假合规办理",
    (
        WorkflowStep("check_requirements", "核对请假材料", check_requirements),
        WorkflowStep("check_history_conflict", "核对历史假单冲突", check_history_conflict),
        WorkflowStep("draft_leave_card", "起草请假确认卡", draft_leave_card),
        WorkflowStep("finalize_submission", "核验请假提交结果", finalize_submission),
    ),
)

