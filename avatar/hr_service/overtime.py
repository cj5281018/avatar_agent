"""Overtime requests, assigned approvals and transactional balance credit."""
from __future__ import annotations

from avatar_contract.overtime import validate_overtime

from .db import ServiceError, identifier, now
from .protocol import text

ACTIONS = {
    "request_overtime": {"workDate": "YYYY-MM-DD", "hours": "0.5–16", "overtimeType": "string",
                         "compensation": "string", "reason": "string"},
    "list_my_overtime": {},
    "list_pending_overtime": {},
    "review_overtime": {"requestId": "string", "decision": "approve or reject", "note": "optional"},
}


def overtime_view(store, row):
    return {
        "id": row["id"],
        "requester": {"handle": row["requester_handle"], "displayName": row["requester_name"]},
        "workDate": row["work_date"], "hours": row["hours"], "overtimeType": row["overtime_type"],
        "compensation": row["compensation"], "reason": store.open(row["encrypted_reason"]),
        "status": row["status"], "createdAt": row["created_at"], "updatedAt": row["updated_at"],
    }


def _request(db, request_id):
    row = db.execute("SELECT * FROM overtime_requests WHERE id=?", (request_id,)).fetchone()
    if row is None:
        raise ServiceError("加班单不存在", 404)
    return row


def submit(db, store, identity, params, key):
    from .leaves import approvers, employee

    if not key or len(key) > 200:
        raise ServiceError("提交需要有效的协议 requestId")
    try:
        fields = validate_overtime(params)
    except ValueError as exc:
        raise ServiceError(str(exc)) from None
    handle = identity["handle"]
    requester = employee(db, handle)
    row = db.execute("SELECT * FROM overtime_requests WHERE requester_handle=? AND request_key=?",
                     (handle, key)).fetchone()
    signature = tuple(fields[name] for name in ("workDate", "hours", "overtimeType", "compensation", "reason"))
    if row is not None:
        saved = (row["work_date"], row["hours"], row["overtime_type"], row["compensation"],
                 store.open(row["encrypted_reason"]))
        if saved != signature:
            raise ServiceError("同一 requestId 已用于不同内容的加班申请", 409)
        return {"request": overtime_view(store, row)}
    people = approvers(db, requester)
    if not people:
        raise ServiceError("HR 目录还没有配置该人员的审批人", 409)
    operation, stamp = identifier("overtime"), now()
    work_date, hours, kind, compensation, reason = signature
    db.execute("""
        INSERT INTO overtime_requests(id,requester_handle,requester_name,work_date,hours,overtime_type,
            compensation,encrypted_reason,status,created_at,updated_at,request_key)
        VALUES (?,?,?,?,?,?,?,?,'pending',?,?,?)
    """, (operation, handle, identity["displayName"], work_date, hours, kind, compensation,
          store.seal(reason), stamp, stamp, key))
    db.executemany("INSERT INTO overtime_approvals(request_id,approver_handle,approver_name) VALUES (?,?,?)",
                   [(operation, person["handle"], person["display_name"]) for person in people])
    return {"request": overtime_view(store, _request(db, operation))}


def review(db, store, identity, params):
    from .leaves import ensure_balance

    row = _request(db, text(params.get("requestId")))
    decision, note = text(params.get("decision")), text(params.get("note"))
    if decision not in ("approve", "reject") or len(note) > 2000:
        raise ServiceError("decision 必须是 approve 或 reject，备注最多 2000 字")
    request_id, handle = row["id"], identity["handle"]
    assigned = db.execute("SELECT status FROM overtime_approvals WHERE request_id=? AND approver_handle=?",
                          (request_id, handle)).fetchone()
    if assigned is None:
        raise ServiceError("你不是这张加班单的审批人", 403)
    final = row["status"] != "pending"
    status = "approved" if decision == "approve" else "rejected"
    if not final and assigned["status"] != "pending" and assigned["status"] != status:
        raise ServiceError("该审批人已提交决定", 409)
    applied = not final and assigned["status"] == "pending"
    if applied:
        stamp = now()
        db.execute("""UPDATE overtime_approvals SET status=?,encrypted_note=?,decided_at=?
                      WHERE request_id=? AND approver_handle=?""",
                   (status, store.seal(note) if note else None, stamp, request_id, handle))
        remaining = db.execute("SELECT 1 FROM overtime_approvals WHERE request_id=? AND status!='rejected'",
                               (request_id,)).fetchone()
        if status == "approved" or remaining is None:
            db.execute("""UPDATE overtime_requests SET status=?,decided_by_handle=?,decided_by_name=?,updated_at=?
                          WHERE id=?""", (status, handle, identity["displayName"], stamp, request_id))
            if status == "approved" and row["overtime_type"] == "rest_day" and row["compensation"] == "compensatory":
                owner = row["requester_handle"]
                ensure_balance(db, owner)
                db.execute("""UPDATE leave_balances SET compensatory_total=ROUND(compensatory_total+?,2),updated_at=?
                              WHERE handle=?""", (round(row["hours"] / 8.0, 2), stamp, owner))
        else:
            db.execute("UPDATE overtime_requests SET updated_at=? WHERE id=?", (stamp, request_id))
        row = _request(db, request_id)
    return {"request": overtime_view(store, row), "decisionApplied": applied, "alreadyFinal": final}


def list_requests(db, store, handle, *, pending=False):
    if pending:
        rows = db.execute("""SELECT r.* FROM overtime_requests r JOIN overtime_approvals a ON a.request_id=r.id
                             WHERE a.approver_handle=? AND a.status='pending' AND r.status='pending'
                             ORDER BY r.created_at,r.id""", (handle,))
    else:
        rows = db.execute("""SELECT * FROM overtime_requests WHERE requester_handle=?
                             ORDER BY created_at DESC,id""", (handle,))
    return [overtime_view(store, row) for row in rows]


def execute(store, identity, action, params, key):
    from .leaves import employee

    with store.connection(write=action in ("request_overtime", "review_overtime")) as db:
        employee(db, identity["handle"])
        if action == "request_overtime":
            return submit(db, store, identity, params, key)
        if action == "review_overtime":
            return review(db, store, identity, params)
        if params:
            raise ServiceError("该动作不接受参数")
        return {"requests": list_requests(db, store, identity["handle"], pending=action == "list_pending_overtime")}

