"""HR overtime drafts served through the gateway's generic action cards."""
from __future__ import annotations

import json

from fastapi import HTTPException

from avatar_contract.overtime import COMPENSATIONS, OVERTIME_TYPES, validate_overtime
from avatar_service.db import now, uid

from .plugins import ActionContext, ActionError

TTL_MS = 30 * 60 * 1000
ACTION_ID = "preview_overtime"
SCHEMA = """
CREATE TABLE IF NOT EXISTS overtime_confirmations (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, employee_id TEXT NOT NULL,
    chat_id TEXT NOT NULL, input_json TEXT NOT NULL, expires_at INTEGER NOT NULL,
    confirmation_started INTEGER NOT NULL DEFAULT 0, overtime_id TEXT
)
"""
INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "workDate": {"type": "string", "format": "date"},
        "hours": {"type": "number", "minimum": 0.5, "maximum": 16},
        "overtimeType": {"type": "string", "enum": list(OVERTIME_TYPES)},
        "compensation": {"type": "string", "enum": list(COMPENSATIONS)},
        "reason": {"type": "string", "minLength": 1, "maxLength": 2000},
    },
    "required": ["workDate", "hours", "overtimeType", "compensation", "reason"],
    "additionalProperties": False,
}


def _owned(db, ctx, operation, chat_id):
    row = db.execute("SELECT * FROM overtime_confirmations WHERE id=?", (operation,)).fetchone()
    if row is None:
        raise ActionError("unknown_operation", "找不到加班确认卡", 404)
    if (row["user_id"], row["employee_id"], row["chat_id"]) != (ctx.user_id, ctx.employee["id"], chat_id):
        raise ActionError("forbidden", "操作与当前员工或会话不匹配", 403)
    return row


def _snapshot(row):
    if row["overtime_id"]:
        status = "submitted"
    elif not row["confirmation_started"] and row["expires_at"] <= now():
        status = "expired"
    else:
        status = "pending"
    return {"operationId": row["id"], "overtimeId": row["overtime_id"], "status": status}


async def preview(ctx: ActionContext, arguments: dict) -> dict:
    try:
        fields = validate_overtime(arguments)
    except ValueError as exc:
        raise ActionError("invalid_arguments", str(exc)) from None
    if not ctx.chat_id or not ctx.record:
        return {"type": "overtime_preview", "input": fields, "persisted": False}
    operation = uid("oop")
    encoded = json.dumps(fields, ensure_ascii=False, sort_keys=True)
    with ctx.store.open() as db:
        db.execute(SCHEMA)
        db.execute("""INSERT INTO overtime_confirmations(id,user_id,employee_id,chat_id,input_json,expires_at)
                      VALUES (?,?,?,?,?,?)""",
                   (operation, ctx.user_id, ctx.employee["id"], ctx.chat_id, encoded, now() + TTL_MS))
    ctx.record(operation, "hr", ACTION_ID, ctx.user_id, ctx.chat_id)
    return {
        "type": "overtime_preview", "operationId": operation, "input": fields,
        "uiCard": {"operationId": operation, "department": "hr", "action": ACTION_ID,
                   "guidance": "请核对加班确认卡并手动确认。确认之前加班申请尚未提交。"},
    }


async def _invoke(ctx, action, arguments, request_id):
    try:
        result = await ctx.bridge.invoke(action, arguments, ctx.login_key, "", request_id)
        return result["data"]
    except HTTPException as exc:
        code = "upstream_unavailable" if exc.status_code >= 500 else "tool_error"
        raise ActionError(code, str(exc.detail), exc.status_code) from None


async def list_mine(ctx: ActionContext, arguments: dict) -> dict:
    if arguments:
        raise ActionError("invalid_arguments", "该动作不接受参数")
    return await _invoke(ctx, "list_my_overtime", {}, uid("srq"))


async def confirm(ctx: ActionContext, operation: str, chat_id: str) -> dict:
    with ctx.store.open() as db:
        db.execute("BEGIN IMMEDIATE")
        row = _owned(db, ctx, operation, chat_id)
        saved = _snapshot(row)
        if saved["status"] == "submitted":
            return saved
        if saved["status"] == "expired":
            raise ActionError("expired_operation", "确认已过期，请重新起草加班申请", 409)
        db.execute("UPDATE overtime_confirmations SET confirmation_started=1 WHERE id=?", (operation,))
    # HR deduplicates this key even if the response is lost or two confirmations race.
    data = await _invoke(ctx, "request_overtime", json.loads(row["input_json"]), operation)
    with ctx.store.open() as db:
        db.execute("UPDATE overtime_confirmations SET overtime_id=? WHERE id=? AND overtime_id IS NULL",
                   (data["request"]["id"], operation))
        return _snapshot(_owned(db, ctx, operation, chat_id))


async def status(ctx: ActionContext, operation: str, chat_id: str) -> dict:
    with ctx.store.open() as db:
        result = _snapshot(_owned(db, ctx, operation, chat_id))
    if result["overtimeId"]:
        requests = (await list_mine(ctx, {}))["requests"]
        entry = next((record for record in requests if record["id"] == result["overtimeId"]), None)
        if entry:
            result["hrStatus"] = entry["status"]
    return result


async def describe(ctx: ActionContext, operation: str, chat_id: str) -> dict:
    with ctx.store.open() as db:
        row = _owned(db, ctx, operation, chat_id)
    fields = json.loads(row["input_json"])
    saved = _snapshot(row)
    if saved["overtimeId"]:
        try:
            saved = await status(ctx, operation, chat_id)
        except ActionError:
            pass
    return {
        "operationId": operation, "department": "hr", "departmentName": "人力资源",
        "action": ACTION_ID, "pluginVersion": "1.0.0", "title": "加班申请", "label": "加班确认卡",
        "rows": [{"label": label, "value": value} for label, value in (
            ("加班日期", fields["workDate"]), ("加班时长", f"{fields['hours']:g} 小时"),
            ("日期类型", OVERTIME_TYPES[fields["overtimeType"]]),
            ("补偿方式", COMPENSATIONS[fields["compensation"]]), ("加班事由", fields["reason"]),
            ("HR 单号", saved["overtimeId"] or "尚未提交"), ("状态", saved.get("hrStatus", saved["status"])),
        )],
        "allowed": ["confirm", "status", "open_hr"] if saved["status"] == "pending" else ["status", "open_hr"],
    }

