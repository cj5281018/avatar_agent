from __future__ import annotations

from pathlib import Path

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from avatar_service.db import now, uid
from avatar_service.leave_confirmation import LEAVE_TYPES, validate_leave, view
from avatar_service.stream import Turn

from . import hr_overtime_card
from .plugins import ActionContext, ActionError, DepartmentPlugin, PluginAction, PluginSkill

class LeaveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    startDate: str
    endDate: str
    leaveType: str
    reason: str


leave_schema = LeaveInput.model_json_schema()
leave_schema["properties"]["leaveType"]["enum"] = sorted(LEAVE_TYPES)
leave_schema["properties"]["leaveType"]["description"] = "Use annual for 年假."

async def hr_describe(ctx: ActionContext, operation_id: str, chat_id: str) -> dict:
    from avatar_service.leave_confirmation import view

    with ctx.store.open() as db:
        card = view(ctx.bridge.confirmations.owned(db, ctx.employee["id"], chat_id, operation_id))
    fields = card.get("input", {})
    submitted = bool(card.get("leaveId"))
    pending = card.get("status") in ("pending", "confirmed")
    hr_status = None
    if submitted:
        try:
            history = await ctx.bridge.invoke("list_my_requests", {}, ctx.login_key, "", uid("srq"))
            entry = next(
                (record for record in history["data"]["requests"] if record["id"] == card["leaveId"]),
                None,
            )
            hr_status = entry["status"] if entry else None
        except Exception:
            hr_status = None
    allowed = (
        ["status", "open_hr"]
        if submitted
        else ["confirm", "status", "open_hr"]
        if pending
        else ["status", "open_hr"]
    )
    return {
        "department": "hr",
        "departmentName": "人力资源",
        "action": "leave",
        "pluginVersion": "1.0.0",
        "operationId": operation_id,
        "title": "请假申请",
        "label": "请假确认卡",
        "rows": [
            {"label": "开始日期", "value": fields.get("startDate", "—")},
            {"label": "结束日期", "value": fields.get("endDate", "—")},
            {"label": "假别", "value": fields.get("leaveType", "—")},
            {"label": "事由", "value": fields.get("reason", "—")},
            {"label": "HR 单号", "value": card.get("leaveId") or "尚未提交"},
            {"label": "状态", "value": hr_status or card.get("status", "—")},
        ],
        "allowed": allowed,
    }


async def hr_preview(ctx: ActionContext, arguments: dict) -> dict:
    fields = validate_leave(arguments)
    if not ctx.chat_id:
        # MCP clients without a chat session get a read-only preview.
        return {"type": "leave_preview", "input": fields, "persisted": False}
    with ctx.store.open() as db:
        db.execute(
            "INSERT OR IGNORE INTO sessions(id,user_id,title,created_at,updated_at) VALUES (?,?,?,?,?)",
            (ctx.chat_id, ctx.employee["id"], "工作台请假", now(), now()),
        )
    item = ctx.bridge.confirmations.propose(
        Turn(ctx.chat_id, ctx.employee["id"], ctx.login_key), fields
    )
    if ctx.record:
        ctx.record(item["operationId"], "hr", "preview_leave", ctx.user_id, ctx.chat_id)
    return {
        "type": "leave_preview",
        **item,
        "uiCard": {
            "operationId": item["operationId"],
            "department": "hr",
            "action": "leave",
            "guidance": "请核对请假确认卡并手动确认。不要重复草稿字段或声称已经提交。",
        },
    }


async def hr_list_my_requests(ctx: ActionContext, arguments: dict) -> dict:
    if arguments:
        raise ActionError("invalid_arguments", "该动作不接受参数")
    data = await ctx.bridge.invoke("list_my_requests", {}, ctx.login_key, "", uid("srq"))
    return data["data"]



async def hr_get_leave_balance(ctx: ActionContext, arguments: dict) -> dict:
    if arguments:
        raise ActionError("invalid_arguments", "该动作不接受参数")
    return (await ctx.bridge.invoke("get_leave_balance", {}, ctx.login_key, "", uid("srq")))["data"]


async def hr_list_pending_approvals(ctx: ActionContext, arguments: dict) -> dict:
    if arguments:
        raise ActionError("invalid_arguments", "该动作不接受参数")
    return (await ctx.bridge.invoke("list_pending_approvals", {}, ctx.login_key, "", uid("srq")))["data"]


async def confirm(ctx: ActionContext, operation_id: str, chat_id: str) -> dict:
    return await ctx.bridge.confirm_operation(ctx.employee["id"], ctx.login_key, chat_id, operation_id)


async def status(ctx: ActionContext, operation_id: str, chat_id: str) -> dict:
    with ctx.store.open() as db:
        item = view(ctx.bridge.confirmations.owned(db, ctx.employee["id"], chat_id, operation_id))
    if item.get("leaveId"):
        history = await ctx.bridge.invoke("list_my_requests", {}, ctx.login_key, "", uid("srq"))
        entry = next((row for row in history["data"]["requests"] if row["id"] == item["leaveId"]), None)
        if entry is None:
            raise HTTPException(502, "HR 暂未查到此申请")
        item["hrStatus"] = entry["status"]
    return item


def install_legacy_drafts(app, bridge, authenticate):
    @app.post("/sessions/{session}/leave-drafts", status_code=201)
    def draft(session: str, body: LeaveInput, auth=Depends(authenticate)):
        user, key = auth
        return bridge.confirmations.propose(Turn(session, user["id"], key), body.model_dump())

    @app.get("/sessions/{session}/leave-drafts/{operation}")
    def status(session: str, operation: str, auth=Depends(authenticate)):
        from avatar_service.leave_confirmation import view

        with bridge.store.open() as db:
            return view(bridge.confirmations.owned(db, auth[0]["id"], session, operation))

HR_PLUGIN = DepartmentPlugin(
    id="hr",
    display_name="人力资源",
    version="1.0.0",
    web_entry="/web/me",
    skills=(
        PluginSkill(
            id="hr_leave_sop",
            title="HR 请假办理规范",
            description="检索休假规定，核对年假等请假材料并起草确认卡。",
            instructions=(Path(__file__).parent / "skills/hr_leave_sop/SKILL.md").read_text(encoding="utf-8"),
        ),
    ),
    actions=(
        PluginAction(
            id="preview_leave",
            tool="hr_preview_leave",
            description="预览请假日期、假别和事由，返回待员工核对的内容",
            input_schema=leave_schema,
            handler=hr_preview,
            policy="draft",
            describe=hr_describe,
            card_actions={"confirm": confirm, "status": status},
            summary_fields=("startDate", "endDate", "leaveType"),
        ),
        PluginAction(
            id="list_my_requests",
            tool="hr_list_my_requests",
            description="查询当前员工的请假申请",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=hr_list_my_requests,
            policy="read",
            summary_fields=("id", "status"),
        ),
        PluginAction(
            id="get_leave_balance",
            tool="hr_get_leave_balance",
            description="查询本人的年假、调休可用余额与病假累计",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=hr_get_leave_balance,
            policy="read",
        ),
        PluginAction(
            id="list_pending_approvals",
            tool="hr_list_pending_approvals",
            description="查询分配给本人的待审批请假单",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=hr_list_pending_approvals,
            policy="read",
            roles=("admin", "manager"),
        ),
        PluginAction(
            id=hr_overtime_card.ACTION_ID, tool="hr_preview_overtime",
            description="起草加班申报确认卡，员工手动确认后提交",
            input_schema=hr_overtime_card.INPUT_SCHEMA, handler=hr_overtime_card.preview,
            policy="draft", describe=hr_overtime_card.describe,
            card_actions={"confirm": hr_overtime_card.confirm, "status": hr_overtime_card.status},
            summary_fields=("workDate", "hours", "overtimeType", "compensation"),
        ),
        PluginAction(
            id="list_my_overtime", tool="hr_list_my_overtime", description="查询本人的加班申请和审批状态",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=hr_overtime_card.list_mine, policy="read",
        ),
    ),
)

