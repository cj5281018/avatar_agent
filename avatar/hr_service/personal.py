"""Employee and supervisor personal pages for the HR service.

These pages are a separate surface from the admin console: they are reached
through a single-use ticket issued by Avatar, hold a personal cookie session,
and act strictly as the signed-in employee. The admin cookie is ignored here.

Every page and every write re-validates the Avatar binding behind the session,
so unlinking or letting the binding expire blocks an already-open page.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import secrets
import time
from datetime import date
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from avatar_contract.overtime import COMPENSATIONS, OVERTIME_TYPES

from . import overtime
from .db import ServiceError, setting, set_setting
from .leaves import employee, execute, leave_balance

COOKIE = "hr_personal"
TTL_MS = 2 * 60 * 60 * 1000
CSRF_FIELD = "csrf"

router = APIRouter()


def _now() -> int:
    return int(time.time() * 1000)


def _gateway(path: str, payload: dict) -> dict:
    base = os.environ.get("HR_AVATAR_BASE_URL", "").rstrip("/")
    token = os.environ.get("AVATAR2_INTERNAL_TOKEN", "")
    if not base or not token:
        raise ServiceError("HR 个人页未配置服务凭据", 503)
    try:
        response = httpx.post(
            base + path,
            json=payload,
            headers={"Authorization": "Bearer " + token},
            timeout=15,
            trust_env=False,
        )
    except httpx.HTTPError as exc:
        raise ServiceError("Avatar 暂时不可用", 503) from exc
    if response.status_code == 410:
        raise ServiceError("票据已失效或已使用", 410)
    if response.status_code == 403:
        raise ServiceError("员工绑定不可用，请从工作台重新进入", 403)
    if response.status_code == 409:
        raise ServiceError("绑定已变更，请从 Avatar 重新进入", 409)
    if not response.is_success:
        raise ServiceError("Avatar 拒绝了请求", 502)
    return response.json()


def _session_key(token: str) -> str:
    return "personal.session." + hashlib.sha256(token.encode()).hexdigest()


def _load_session(request: Request, write: bool = False) -> tuple[str, dict]:
    store = request.app.state.store
    token = request.cookies.get(COOKIE, "")
    if not token:
        raise ServiceError("请从工作台重新进入 HR 页面", 401)
    key = _session_key(token)
    with store.connection() as db:
        raw = setting(db, key)
    if not raw:
        raise ServiceError("登录已过期，请从工作台重新进入", 401)
    record = json.loads(raw)
    if record["expiresAt"] <= _now():
        raise ServiceError("登录已过期，请从工作台重新进入", 401)
    if write and not hmac.compare_digest(
        hashlib.sha256(request.headers.get("x-hr-csrf", "").encode()).hexdigest(),
        hashlib.sha256(record["csrf"].encode()).hexdigest(),
    ):
        raise ServiceError("CSRF 校验失败", 403)
    return key, record


def _identity(store, handle: str) -> dict:
    with store.connection() as db:
        row = employee(db, handle)
    return {
        "handle": row["handle"],
        "displayName": row["display_name"],
        "role": "member",
        "jobTitle": row["job_title"],
    }


def _revalidate(record: dict) -> dict:
    return _gateway(
        "/internal/hr/web-session",
        {"user_id": record["user_id"], "version": record.get("bindingVersion")},
    )


PORTAL_CSS = """
:root{color-scheme:light dark;--ink:#19243a;--secondary:#52617a;--surface:#fff;
    --canvas:#eef2f8;--line:#d8e1ee;--accent:#2549bd;--soft:#e9efff;--fill:#355ad1}
*{box-sizing:border-box}body{margin:0;background:var(--canvas);color:var(--ink);
    font-family:system-ui,"Microsoft YaHei",sans-serif;line-height:1.55}
.top{background:#10223e;color:#fff;padding:1.15rem max(1rem,calc((100% - 1080px)/2))}
.top a{color:#dae6ff;font-weight:600;text-decoration:none}.top a:hover{text-decoration:underline}
.top h1{margin:.75rem 0 .2rem;font-size:clamp(1.45rem,3vw,2rem)}.top p{margin:0;color:#dae6ff}
main{max-width:1112px;margin:auto;padding:1.5rem 1rem 3rem}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,14rem),1fr));gap:1rem;margin-bottom:1.4rem}
.card,.panel{background:var(--surface);border:1px solid var(--line);border-radius:1rem;padding:1.1rem}
.metric{position:relative;border-top:3px solid var(--fill)}.metric:nth-child(2){border-top-color:#16836b}
.metric:nth-child(3){border-top-color:#9b53ba}.metric h2,.card h3{font-size:1rem;margin:0}
.metric p,.card p{margin:.45rem 0}.metric strong{font-size:2rem;letter-spacing:-.03em;font-variant-numeric:tabular-nums}
.muted{color:var(--secondary);font-size:.875rem}progress{width:100%;height:.6rem;accent-color:var(--fill)}
.tabs{display:flex;flex-wrap:wrap;gap:.4rem;margin:0 0 1rem;padding:.35rem;background:var(--soft);border-radius:.8rem}
.tabs a{color:var(--ink);text-decoration:none;border-radius:.55rem;padding:.5rem .8rem;font-weight:600}
.tabs a[aria-current]{color:#fff;background:var(--accent)}.badge{display:inline-block;padding:.15rem .55rem;
    border-radius:999px;background:var(--soft);color:var(--ink);font-size:.78rem;font-weight:600}
.tabs .badge{margin-left:.35rem}.pending{background:#ffedc2;color:#633909}.approved{background:#c9f0e2;color:#075340}
.rejected{background:#ffdce2;color:#7d1936}.cardhead{display:flex;justify-content:space-between;gap:.75rem;align-items:flex-start}
.panel h2{margin:0 0 .7rem;font-size:1.13rem}.records{display:grid;gap:.75rem}.section+.section{margin-top:1.35rem}
.card p{overflow-wrap:anywhere}.actions{display:flex;flex-wrap:wrap;gap:.5rem;margin-top:.6rem}
form{margin-top:.75rem}textarea{width:100%;background:var(--surface);color:var(--ink);font:inherit;border:1px solid var(--line);
    border-radius:.55rem;padding:.55rem;min-height:3.1rem}button{font:inherit;font-weight:600;background:var(--accent);color:white;
    border:1px solid transparent;border-radius:.55rem;padding:.4rem .8rem;cursor:pointer}button.secondary{color:var(--ink);
    background:var(--surface);border-color:var(--line)}.msg{padding:.8rem 1rem;border:1px solid var(--line);border-radius:.75rem;
    margin-bottom:1rem;background:var(--surface)}a:focus-visible,button:focus-visible,textarea:focus-visible{outline:3px solid #748cff;outline-offset:2px}
@media(prefers-color-scheme:dark){:root{--ink:#eef3fc;--secondary:#b8c6de;--surface:#162438;--canvas:#0e192a;
    --line:#344862;--accent:#375cca;--soft:#243959;--fill:#648aff}}
"""

LEAVE_LABELS = {"annual": "年假", "sick": "病假", "personal": "事假", "compensatory": "调休", "other": "其他"}
STATUS_LABELS = {"pending": "待审批", "approved": "已批准", "rejected": "已拒绝", "cancelled": "已撤回"}


def _workbench_url():
    configured = os.getenv("APP_URL", "http://localhost:8300").strip()
    try:
        url = urlsplit(configured)
        if url.scheme in ("http", "https") and url.hostname and not url.username and not url.password:
            return configured
    except ValueError:
        pass
    return "http://localhost:8300"


def _page(title: str, body: str, record: dict | None = None, message: str = "") -> HTMLResponse:
    identity = ""
    if record:
        name = html.escape(record["displayName"])
        handle = html.escape(record["handle"])
        position = html.escape(record.get("position") or "员工")
        identity = f"<p>{name} · @{handle} · {position}</p>"
    message_html = f'<div class="msg" role="alert">{html.escape(message)}</div>' if message else ""
    return HTMLResponse(
        headers={"cache-control": "no-store", "referrer-policy": "no-referrer"},
        content=f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="hr-csrf" content="{html.escape(record["csrf"]) if record else ""}">
<title>{html.escape(title)} · HR</title><style>{PORTAL_CSS}</style></head>
<body><header class="top"><a href="{html.escape(_workbench_url())}">← 返回 Avatar 工作台</a>
<h1>{html.escape(title)}</h1>{identity}</header><main>{message_html}{body}</main></body></html>""",
    )


def _metrics(balance):
    cards = []
    for prefix, title in (("annual", "年假可用余额"), ("compensatory", "调休可用余额")):
        total, used, pending, available = (
            balance[prefix + field] for field in ("Total", "Used", "Pending", "Available")
        )
        percentage = min(100, max(0, 100 * available / total)) if total else 0
        note = '<p class="muted">休息日加班获批后，按实际时长折算入账。</p>' if prefix == "compensatory" else ""
        cards.append(f'<section class="card metric"><h2>{title}</h2><p><strong>{available:g}</strong> 天'
                     f'<span class="muted"> / 共 {total:g} 天</span></p>'
                     f'<progress max="100" value="{percentage:g}" aria-label="{title}占比"></progress>'
                     f'<p class="muted">已用 {used:g} 天 · 待审批占用 {pending:g} 天</p>{note}</section>')
    cards.append(f'<section class="card metric"><h2>本年病假累计</h2>'
                 f'<p><strong>{balance["sickUsed"]:g}</strong> 天</p>'
                 '<p class="muted">按本自然年内已批准的病假天数汇总。</p></section>')
    return '<div class="metrics">' + "".join(cards) + '</div>'


@router.post("/web/enter")
@router.post("/web/ticket")
async def exchange_ticket(request: Request):
    # POST only: the ticket travels in the body, never in a URL or referrer.
    raw = (await request.body()).decode("utf-8", "ignore")
    ticket = parse_qs(raw).get("ticket", [""])[0]
    record = _gateway("/internal/hr/ticket/consume", {"ticket": ticket})
    token = secrets.token_urlsafe(32)
    entry = {
        "user_id": record["user_id"],
        "handle": record["handle"],
        "displayName": record["displayName"],
        "bindingVersion": record.get("bindingVersion"),
        "csrf": secrets.token_urlsafe(24),
        "expiresAt": _now() + TTL_MS,
    }
    with request.app.state.store.connection(write=True) as db:
        set_setting(db, _session_key(token), json.dumps(entry))
    requested = record.get("target") or "me"
    if requested == "approvals":
        target = "/web/approvals"
    elif requested.startswith("request:"):
        target = "/web/request/" + requested.split(":", 1)[1]
    else:
        target = "/web/me"
    response = RedirectResponse(target, status_code=303)
    response.headers["cache-control"] = "no-store"
    response.headers["referrer-policy"] = "no-referrer"
    response.set_cookie(
        COOKIE,
        token,
        max_age=TTL_MS // 1000,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        path="/",
    )
    return response


@router.get("/web/logout")
def logout(request: Request):
    response = RedirectResponse("/web/me", status_code=303)
    response.delete_cookie(COOKIE, path="/")
    return response


@router.get("/web/request/{request_id}")
def request_detail(request: Request, request_id: str):
    try:
        _key, record = _load_session(request)
        _revalidate(record)
        store = request.app.state.store
        with store.connection() as db:
            row = db.execute("SELECT * FROM leave_requests WHERE id=?", (request_id,)).fetchone()
        if row is None or row["requester_handle"] != record["handle"]:
            raise ServiceError("无权查看该申请", 403)
        body = (
            f'<article class="card" data-testid="request-detail"><h3>{html.escape(row["leave_type"])} · '
            f'{html.escape(row["start_date"])} → {html.escape(row["end_date"])}</h3>'
            f'<p>{html.escape(store.open(row["encrypted_reason"]))}</p>'
            f'<p class="muted">单号 {html.escape(row["id"])} · 状态 {html.escape(row["status"])}</p>'
            f'</article>'
        )
        return _page("申请详情", body, record)
    except ServiceError as exc:
        return _page("无法查看", f'<p class="muted">{html.escape(str(exc))}</p>', None, str(exc))


def _status(status):
    label = STATUS_LABELS.get(status, "状态未知")
    tone = status if status in STATUS_LABELS else ""
    return f'<span class="badge {tone}">{label}</span>'


def _form(path, csrf, *, review=False):
    controls = '<button type="submit" class="secondary">撤回</button>'
    if review:
        controls = (
            '<label>审批备注（选填）<textarea name="note" maxlength="2000" rows="2"></textarea></label>'
            '<div class="actions"><button name="decision" value="approve">同意</button>'
            '<button class="secondary" name="decision" value="reject">拒绝</button></div>'
        )
    return (f'<form method="post" action="{html.escape(path)}">'
            f'<input type="hidden" name="{CSRF_FIELD}" value="{html.escape(csrf)}">{controls}</form>')


def _card(title, detail, reason, status, actions=""):
    return (f'<article class="card"><div class="cardhead"><h3>{html.escape(title)}</h3>{_status(status)}</div>'
            f'<p>{html.escape(reason)}</p><p class="muted">{html.escape(detail)}</p>{actions}</article>')


def _leave_cards(store, rows, csrf, *, review=False):
    cards = []
    for row in rows:
        request_id = row["id"]
        kind = LEAVE_LABELS.get(row["leave_type"], row["leave_type"])
        title = f'{kind} · {row["start_date"]} 至 {row["end_date"]}'
        if review:
            title = f'{row["requester_name"]} · {title}'
        actions = ""
        if review:
            actions = _form(f"/web/approvals/{request_id}/approve", csrf, review=True)
        elif row["status"] == "pending":
            actions = _form(f"/web/request/{request_id}/cancel", csrf)
        cards.append(_card(title, f"单号 {request_id}", store.open(row["encrypted_reason"]), row["status"], actions))
    return "".join(cards) or '<p class="muted">没有请假申请。</p>'


def _overtime_cards(rows, csrf=None):
    cards = []
    for row in rows:
        title = f'{row["requester"]["displayName"]} · {row["workDate"]} · {row["hours"]:g} 小时'
        detail = f'{row["id"]} · {OVERTIME_TYPES[row["overtimeType"]]} · {COMPENSATIONS[row["compensation"]]}'
        actions = _form(f'/web/overtime/{row["id"]}/review', csrf, review=True) if csrf is not None else ""
        cards.append(_card(title, detail, row["reason"], row["status"], actions))
    return "".join(cards) or '<p class="muted">没有加班申请。</p>'


def _tabs(active, can_review, count):
    tabs = [("leave", "/web/me", "请假记录"), ("overtime", "/web/me?tab=overtime", "加班记录")]
    if can_review:
        tabs.append(("approvals", "/web/approvals", f'待我审批 <span class="badge">{count}</span>'))
    links = []
    for key, href, name in tabs:
        current = ' aria-current="page"' if active == key else ""
        links.append(f'<a href="{href}"{current}>{name}</a>')
    return '<nav class="tabs" aria-label="假勤记录">' + "".join(links) + '</nav>'


def _portal(request, active):
    try:
        _, record = _load_session(request)
        identity = _revalidate(record) or {}
        store = request.app.state.store
        handle = record["handle"]
        with store.connection(write=True) as db:
            person = employee(db, handle)
            balance = leave_balance(db, person, sick_year=date.today().year)["balance"]
            pending_leave = db.execute(
                """SELECT r.* FROM leave_requests r JOIN leave_approvals a ON a.request_id=r.id
                   WHERE a.approver_handle=? AND a.status='pending' AND r.status='pending'
                   ORDER BY r.created_at,r.id""", (handle,),
            ).fetchall()
            pending_overtime = overtime.list_requests(db, store, handle, pending=True)
            assigned_approver = db.execute(
                """SELECT 1 FROM employees e, json_each(e.approvers_json) a
                   WHERE e.active=1 AND e.handle<>? AND a.value=? LIMIT 1""", (handle, handle),
            ).fetchone()
            count = len(pending_leave) + len(pending_overtime)
            can_review = identity.get("role") in ("admin", "manager") or bool(assigned_approver or count)
            if active == "approvals" and not can_review:
                return RedirectResponse("/web/me", status_code=303)
            if active == "approvals":
                sections = (
                    '<section class="section"><h2>待审批请假</h2><div class="records">'
                    + _leave_cards(store, pending_leave, record["csrf"], review=True) + '</div></section>'
                    '<section class="section"><h2>待审批加班</h2><div class="records">'
                    + _overtime_cards(pending_overtime, record["csrf"]) + '</div></section>'
                )
            elif active == "overtime":
                rows = overtime.list_requests(db, store, handle)
                sections = '<h2>加班记录</h2><div class="records">' + _overtime_cards(rows) + '</div>'
            else:
                rows = db.execute("SELECT * FROM leave_requests WHERE requester_handle=? ORDER BY created_at DESC,id",
                                  (handle,)).fetchall()
                sections = '<h2>请假记录</h2><div class="records">' + _leave_cards(store, rows, record["csrf"]) + '</div>'
        position = person["job_title"] or "员工"
        if can_review:
            position += " · 审批人"
        title = "HR 假勤与审批门户" if can_review else "HR 员工自助门户"
        return _page(title, _metrics(balance) + _tabs(active, can_review, count)
                     + f'<div class="panel">{sections}</div>', {**record, "position": position})
    except ServiceError as exc:
        return _page("无法访问", "", None, str(exc))


@router.get("/web/me")
def my_requests(request: Request):
    return _portal(request, "overtime" if request.query_params.get("tab") == "overtime" else "leave")


@router.get("/web/approvals")
def my_approvals(request: Request):
    return _portal(request, "approvals")


async def _verified_form(request):
    _, record = _load_session(request)
    fields = parse_qs((await request.body()).decode("utf-8", "ignore"))
    submitted = fields.get(CSRF_FIELD, [""])[0]
    if not hmac.compare_digest(submitted.encode(), record["csrf"].encode()):
        raise ServiceError("CSRF 校验失败", 403)
    _revalidate(record)
    return record, fields


@router.post("/web/request/{request_id}/cancel")
async def cancel(request: Request, request_id: str):
    try:
        record, _ = await _verified_form(request)
        store = request.app.state.store
        execute(store, _identity(store, record["handle"]), "cancel_leave", {"requestId": request_id}, "")
        return RedirectResponse("/web/me", status_code=303)
    except ServiceError as exc:
        response = _page("撤回失败", "", None, str(exc))
        response.status_code = exc.status
        return response


@router.post("/web/approvals/{request_id}/approve")
async def approve(request: Request, request_id: str):
    try:
        record, fields = await _verified_form(request)
        store = request.app.state.store
        identity = _identity(store, record["handle"])
        with store.connection() as db:
            assigned = db.execute(
                """SELECT 1 FROM leave_approvals a JOIN leave_requests r ON r.id=a.request_id
                   WHERE a.request_id=? AND a.approver_handle=? AND a.status='pending'
                   AND r.status='pending'""",
                (request_id, record["handle"]),
            ).fetchone()
        if assigned is None:
            raise ServiceError("这笔申请没有分配给你，或已处理", 403)
        execute(
            store,
            identity,
            "review_leave",
            {"requestId": request_id, "decision": fields.get("decision", ["approve"])[0],
             "note": fields.get("note", [""])[0]},
            "web_" + secrets.token_urlsafe(16),
        )
        return RedirectResponse("/web/approvals", status_code=303)
    except ServiceError as exc:
        return _page("审批失败", f'<p class="muted">{html.escape(str(exc))}</p>', None, str(exc))


@router.post("/web/overtime/{request_id}/review")
async def review_overtime(request: Request, request_id: str):
    try:
        record, fields = await _verified_form(request)
        store = request.app.state.store
        execute(store, _identity(store, record["handle"]), "review_overtime",
                {"requestId": request_id, "decision": fields.get("decision", [""])[0],
                 "note": fields.get("note", [""])[0]}, "")
        return RedirectResponse("/web/approvals", status_code=303)
    except ServiceError as exc:
        response = _page("审批失败", "", None, str(exc))
        response.status_code = exc.status
        return response
