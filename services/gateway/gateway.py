from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import compare_digest

import httpx

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .actions import install_actions
from .bindings import EmployeeBindings
from .plugins import (
    ActionContext,
    ActionError,
    CatalogError,
    build_catalog,
)
from .plugin_loader import load_plugins
from .plugins_hr import install_legacy_drafts
from .remote_plugins import RemoteConfig, RemoteRegistry
from .workflows import WorkflowEngine
from .workflow_hr_leave import HR_LEAVE_WORKFLOW
from avatar_service.db import Store, digest, now, uid
from avatar_service.hr_bridge import HrBridge

logger = logging.getLogger("uvicorn.error")


def _record_operation(
    store, operation: str, department: str, action: str, user_id: str, chat_id: str | None
) -> None:
    with store.open() as db:
        db.execute(
            """INSERT OR REPLACE INTO action_operations
               (operation_id, department, action, user_id, chat_id, created_at)
               VALUES (?,?,?,?,?,?)""",
            (operation, department, action, user_id, chat_id, int(__import__("time").time() * 1000)),
        )



CATALOG = build_catalog(load_plugins())


async def execute_action(
    ctx: ActionContext, tool: str, arguments: object, *, surface: str = "tool"
) -> dict:
    """Shared dispatch for every entry point (MCP and internal tools).

    Ordinary tool entries execute only ``read`` and ``draft`` actions. A
    ``write`` action (or an unknown policy, defensively) is refused before the
    handler runs; official writes stay on their human-triggered paths.
    """
    route = CATALOG.route(tool) if isinstance(tool, str) else None
    if route is None:
        raise ActionError("unknown_tool", "未知工具或参数不正确")
    if not isinstance(arguments, dict):
        raise ActionError("invalid_arguments", "参数格式不正确")
    _plugin, action = route
    if not action.allows_role(dict(ctx.employee or {}).get("role")):
        raise ActionError("forbidden", "当前角色无权执行该动作", 403)
    if surface == "tool" and action.policy not in ("read", "draft"):
        raise ActionError("approval_required", "该动作需要人工确认后执行", 403)
    try:
        return await action.handler(ctx, arguments)
    except ActionError:
        raise
    except HTTPException as exc:
        code = "upstream_unavailable" if exc.status_code >= 500 else "invalid_arguments"
        raise ActionError(code, str(exc.detail), 400) from exc
    except ValidationError as exc:
        raise ActionError("invalid_arguments", "参数校验失败", 400) from exc
    except Exception:
        logger.exception("action %s failed", tool)
        raise ActionError("tool_error", "工具执行失败") from None


def _valid_target(target: str) -> bool:
    if target in ("me", "approvals"):
        return True
    if target.startswith("request:"):
        return bool(__import__("re").fullmatch(r"request:[A-Za-z0-9_-]{1,80}", target))
    return False


def _service_allowed(authorization: str) -> bool:
    secret = os.environ.get("AVATAR2_INTERNAL_TOKEN", "")
    return bool(secret) and compare_digest(authorization.encode(), ("Bearer " + secret).encode())


def create_app(directory=None, *, remote_transport=None, remote_clock=time.monotonic):
    bridge = HrBridge()
    bridge.receiver = None

    @asynccontextmanager
    async def lifespan(app):
        app.state.store = Store(directory or Path(os.environ["AVATAR2_DATA_DIR"]))
        with app.state.store.open() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS web_tickets (
                    ticket_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    target TEXT NOT NULL,
                    expires_at INTEGER NOT NULL,
                    used_at INTEGER,
                    binding_version TEXT
                )"""
            )
        with app.state.store.open() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS action_operations (
                    operation_id TEXT PRIMARY KEY,
                    department TEXT NOT NULL,
                    action TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    chat_id TEXT,
                    created_at INTEGER NOT NULL
                )"""
            )
            columns = {row["name"] for row in db.execute("PRAGMA table_info(web_tickets)")}
            if "binding_version" not in columns:
                db.execute("ALTER TABLE web_tickets ADD COLUMN binding_version TEXT")
        bridge.start(app.state.store, lambda owner, event: None)
        definitions = (HR_LEAVE_WORKFLOW,) if HR_LEAVE_WORKFLOW.department in CATALOG.plugins else ()
        app.state.workflows = WorkflowEngine(app.state.store, definitions)
        encryption_key = os.environ.get('AVATAR2_BINDING_KEY')
        app.state.bindings = EmployeeBindings(app.state.store, encryption_key.encode()) if encryption_key else None
        async with httpx.AsyncClient(transport=remote_transport, trust_env=False) as client:
            registry = RemoteRegistry(app.state.store, lambda: CATALOG, client, remote_clock, encryption_key)
            app.state.remote_plugins = registry
            restore = asyncio.create_task(registry.restore())
            try:
                yield
            finally:
                restore.cancel()
                await asyncio.gather(restore, return_exceptions=True)
                registry.close()

    app = FastAPI(title="avatar2", lifespan=lifespan)

    def recorder(operation: str, department: str, action: str, user_id: str, chat_id: str | None) -> None:
        _record_operation(app.state.store, operation, department, action, user_id, chat_id)

    def authenticate(request: Request, authorization: str = Header(default="")):
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token or len(token) > 200:
            raise HTTPException(401, "需要员工凭据")
        key = digest(token)
        user = request.app.state.store.login_user(key)
        if not user:
            raise HTTPException(401, "员工登录已失效")
        return user, key

    app.include_router(bridge.routes(authenticate))

    @app.post("/sessions", status_code=201)
    def create_session(request: Request, auth=Depends(authenticate)):
        session, stamp = uid("ses"), now()
        with request.app.state.store.open() as db:
            db.execute(
                "INSERT INTO sessions(id,user_id,title,created_at,updated_at) VALUES (?,?,?,?,?)",
                (session, auth[0]["id"], "avatar2", stamp, stamp),
            )
        return {"sessionId": session}

    install_legacy_drafts(app, bridge, authenticate)

    @app.post("/mcp")
    async def mcp(request: Request, authorization: str = Header(default="")):
        payload = await request.json()
        if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
            return JSONResponse({"jsonrpc": "2.0", "id": None,
                                 "error": {"code": -32600, "message": "Invalid Request"}}, status_code=400)
        method = payload.get("method")
        _, _, token = authorization.partition(" ")
        discovery = os.environ.get("AVATAR2_DISCOVERY_TOKEN", "")
        discovery_allowed = bool(discovery and compare_digest(token.encode(), discovery.encode()))
        auth = None if discovery_allowed else authenticate(request, authorization)
        if "id" not in payload:
            return Response(status_code=202)
        envelope = {"jsonrpc": "2.0", "id": payload["id"]}
        params = payload.get("params") or {}
        if not isinstance(params, dict):
            return {**envelope, "error": {"code": -32602, "message": "Invalid params"}}

        if method == "initialize":
            result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                      "serverInfo": {"name": "avatar2", "version": "0.1.0"}}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            # Protocol-shaped definitions only; trace metadata is served by the
            # internal catalog endpoint.
            result = {"tools": CATALOG.protocol_tools(
                role=auth[0]["role"] if auth else None, public_only=auth is None,
            )}
        elif method in ("prompts/list", "prompts/get"):
            prompts = request.app.state.remote_plugins.prompts(
                auth[0]["role"] if auth else None, public_only=auth is None,
            )
            if method == "prompts/list":
                result = {"prompts": [
                    {"name": skill.id, "title": skill.title, "description": skill.description}
                    for skill in prompts.values()
                ]}
            else:
                name = params.get("name")
                skill = prompts.get(name) if isinstance(name, str) else None
                if skill is None:
                    return {**envelope, "error": {"code": -32602, "message": "Unknown prompt"}}
                result = {"description": skill.description, "messages": [
                    {"role": "user", "content": {"type": "text", "text": skill.instructions}}
                ]}
        elif method in ("resources/list", "resources/templates/list"):
            result = {{"resources/list": "resources", "resources/templates/list": "resourceTemplates"}[method]: []}
        elif method == "tools/call":
            if auth is None:
                raise HTTPException(403, "工具执行需要个人凭据")
            name, arguments = params.get("name"), params.get("arguments", {})
            ctx = ActionContext(
                bridge=bridge,
                store=request.app.state.store,
                user_id=auth[0]["id"],
                login_key=auth[1],
                chat_id=None,
                employee=auth[0],
                record=recorder,
            )
            try:
                data = await execute_action(ctx, name, arguments)
                result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]}
            except ActionError as exc:
                payload_error = {"errorCode": exc.code, "message": exc.message}
                result = {
                    "isError": True,
                    "structuredContent": payload_error,
                    "content": [{"type": "text", "text": json.dumps(payload_error, ensure_ascii=False)}],
                }
        else:
            return {**envelope, "error": {"code": -32601, "message": "Method not found"}}
        return {**envelope, "result": result}

    from .cards import install_cards
    install_cards(app, bridge, authenticate)
    install_actions(app, bridge, lambda: CATALOG, execute_action, recorder, service_allowed=_service_allowed)

    def remote_admin(request: Request, authorization: str = Header(default="")):
        if not _service_allowed(authorization):
            raise HTTPException(401, "服务凭据无效")
        return request.app.state.remote_plugins

    async def remote_change(operation, *args):
        try:
            return await operation(*args)
        except ActionError as exc:
            raise HTTPException(exc.status, detail={"errorCode": exc.code, "message": exc.message}) from None
        except CatalogError:
            raise HTTPException(400, detail={
                "errorCode": "invalid_catalog", "message": "远程部门的工具或 Skill 定义无效或存在冲突",
            }) from None
        except ValidationError:
            raise HTTPException(400, detail={"errorCode": "invalid_config", "message": "远程部门配置无效"}) from None

    @app.post("/internal/plugins/remote")
    async def register_remote(request: Request, registry=Depends(remote_admin)):
        try:
            config = RemoteConfig.model_validate(await request.json())
        except ValueError:
            raise HTTPException(400, detail={"errorCode": "invalid_config", "message": "远程部门配置无效"}) from None
        return await remote_change(registry.register, config)

    @app.get("/internal/plugins/remote")
    async def list_remote(registry=Depends(remote_admin)):
        return {"plugins": registry.list()}

    @app.post("/internal/plugins/remote/{department}/refresh")
    async def refresh_remote(department: str, registry=Depends(remote_admin)):
        return await remote_change(registry.refresh, department)

    @app.delete("/internal/plugins/remote/{department}", status_code=204)
    async def remove_remote(department: str, registry=Depends(remote_admin)):
        await remote_change(registry.remove, department)
        return Response(status_code=204)

    @app.post("/internal/hr/web-ticket")
    def web_ticket(
        response: Response, body: dict, authorization: str = Header(default="")
    ):
        response.headers["cache-control"] = "no-store"
        if not _service_allowed(authorization):
            raise HTTPException(401, "服务凭据无效")
        user_id = body.get("user_id")
        target = body.get("target")
        if not isinstance(user_id, str) or len(user_id) > 64:
            raise HTTPException(400, "用户标识无效")
        if not isinstance(target, str) or not _valid_target(target):
            raise HTTPException(400, "目标页面无效")
        bindings = request_bindings = app.state.bindings
        if bindings is None:
            raise HTTPException(503, "员工绑定未配置")
        bindings.resolve(user_id)
        version = bindings.current_version(user_id)
        ticket = secrets.token_urlsafe(32)
        expires = int(time.time() * 1000) + 60_000
        with app.state.store.open() as db:
            db.execute(
                "INSERT INTO web_tickets(ticket_hash,user_id,target,expires_at,binding_version) "
                "VALUES (?,?,?,?,?)",
                (
                    hashlib.sha256(ticket.encode()).hexdigest(),
                    user_id,
                    target,
                    expires,
                    version,
                ),
            )
        return {"ticket": ticket, "expiresAt": expires, "target": target}

    @app.post("/internal/hr/ticket/consume")
    def consume_ticket(
        response: Response, body: dict, authorization: str = Header(default="")
    ):
        response.headers["cache-control"] = "no-store"
        if not _service_allowed(authorization):
            raise HTTPException(401, "服务凭据无效")
        ticket = body.get("ticket")
        if not isinstance(ticket, str) or not ticket or len(ticket) > 200:
            raise HTTPException(400, "票据无效")
        digest_value = hashlib.sha256(ticket.encode()).hexdigest()
        stamp = int(time.time() * 1000)
        with app.state.store.open() as db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute(
                """UPDATE web_tickets SET used_at=?
                   WHERE ticket_hash=? AND used_at IS NULL AND expires_at>?""",
                (stamp, digest_value, stamp),
            ).rowcount
            row = db.execute(
                "SELECT user_id,target,binding_version FROM web_tickets WHERE ticket_hash=?",
                (digest_value,)
            ).fetchone()
        if changed != 1 or row is None:
            raise HTTPException(410, "票据已失效或已使用")
        if app.state.bindings is None:
            raise HTTPException(503, "员工绑定未配置")
        employee, _key = app.state.bindings.resolve(row["user_id"])
        app.state.bindings.check_version(row["user_id"], row["binding_version"])
        return {
            "user_id": row["user_id"],
            "handle": employee["handle"],
            "displayName": employee["name"],
            "target": row["target"],
            "bindingVersion": row["binding_version"],
        }

    @app.post("/internal/hr/web-session")
    def web_session(body: dict, authorization: str = Header(default="")):
        """Re-validate the binding behind an already-open personal page."""
        if not _service_allowed(authorization):
            raise HTTPException(401, "服务凭据无效")
        user_id = body.get("user_id")
        version = body.get("version")
        if not isinstance(user_id, str):
            raise HTTPException(400, "用户标识无效")
        if app.state.bindings is None:
            raise HTTPException(503, "员工绑定未配置")
        employee, _key = app.state.bindings.resolve(user_id)
        app.state.bindings.check_version(user_id, version)
        return {
            "user_id": user_id,
            "handle": employee["handle"],
            "displayName": employee["name"],
            "bindingVersion": version,
        }

    @app.get("/internal/operations/{operation}")
    def operation(operation: str, authorization: str = Header(default="")):
        if not _service_allowed(authorization):
            raise HTTPException(401, "服务凭据无效")
        with app.state.store.open() as db:
            row = db.execute(
                "SELECT department,action,user_id,chat_id FROM action_operations WHERE operation_id=?",
                (operation,),
            ).fetchone()
        if row:
            return {
                "operationId": operation,
                "department": row["department"],
                "action": row["action"],
                "userId": row["user_id"],
                "chatId": row["chat_id"],
                "legacy": False,
            }
        # Operations created before the registry existed: only HR leave drafts
        # used this prefix, and the HR adapter re-checks ownership.
        if operation.startswith("lop_"):
            return {"operationId": operation, "department": "hr", "action": "leave", "legacy": True}
        raise HTTPException(404, "找不到该操作")

    @app.post("/internal/adapters/{department}/{action}/describe")
    async def adapter(
        department: str,
        action: str,
        body: dict,
        authorization: str = Header(default=""),
    ):
        if not _service_allowed(authorization):
            raise HTTPException(401, "服务凭据无效")
        operation_id = body.get("operationId")
        user_id = body.get("user_id")
        chat_id = body.get("chatId")
        if not all(isinstance(value, str) and value for value in (operation_id, user_id, chat_id)):
            raise HTTPException(400, "参数不完整")

        with app.state.store.open() as db:
            record = db.execute(
                "SELECT department,action,user_id,chat_id FROM action_operations WHERE operation_id=?",
                (operation_id,),
            ).fetchone()
        if record is not None:
            if (
                record["department"] != department
                or record["action"] != action
                or record["user_id"] != user_id
                or record["chat_id"] != chat_id
            ):
                raise HTTPException(403, "操作与调用身份不匹配")
        elif not (operation_id.startswith("lop_") and department == "hr" and action == "leave"):
            raise HTTPException(404, "找不到该操作")

        lookup_action = "preview_leave" if (department == "hr" and action == "leave") else action
        resolved = CATALOG.action(department, lookup_action)
        if resolved is None:
            raise HTTPException(404, "没有该部门的动作")
        plugin, plugin_action = resolved
        if plugin_action.describe is None:
            raise HTTPException(404, "没有该动作的描述适配器")
        bindings = app.state.bindings
        if bindings is None:
            raise HTTPException(503, "员工绑定未配置")
        employee, key = bindings.resolve(user_id)
        if not plugin_action.allows_role(employee["role"]):
            raise HTTPException(403, "当前角色无权执行该动作")
        ctx = ActionContext(
            bridge=bridge,
            store=app.state.store,
            user_id=user_id,
            login_key=key,
            chat_id=chat_id,
            employee=employee,
            record=recorder,
        )
        return await plugin_action.describe(ctx, operation_id, chat_id)

    @app.get("/internal/catalog")
    def catalog(authorization: str = Header(default="")):
        if not _service_allowed(authorization):
            raise HTTPException(401, "服务凭据无效")
        return {"tools": CATALOG.metadata(), "plugins": CATALOG.describe(), "skills": CATALOG.skills()}

    return app
