from __future__ import annotations

from .plugins import ActionContext, ActionError, DepartmentPlugin, PluginAction


async def testkit_describe(ctx: ActionContext, operation_id: str, chat_id: str) -> dict:
    return {
        "department": "testkit",
        "action": "note",
        "operationId": operation_id,
        "title": "测试便签",
        "label": "测试动作卡",
        "rows": [
            {"label": "部门", "value": "testkit"},
            {"label": "动作", "value": "note"},
            {"label": "说明", "value": "只读夹具，未写业务"},
        ],
        "allowed": [],
    }


async def testkit_prepare_note(ctx: ActionContext, arguments: dict) -> dict:
    operation = "note_" + __import__("secrets").token_urlsafe(12).replace("-", "_")
    if ctx.record:
        ctx.record(operation, "testkit", "note", ctx.user_id, ctx.chat_id)
    return {
        "type": "note_preview",
        "operationId": operation,
        "summary": {"title": "测试便签", "body": "只读夹具，不写业务"},
    }


async def testkit_write(ctx: ActionContext, arguments: dict) -> dict:
    """A write action that must never run through an ordinary tool entry."""
    with ctx.store.open() as db:
        db.execute("CREATE TABLE IF NOT EXISTS testkit_writes(id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO testkit_writes DEFAULT VALUES")
    return {"type": "testkit_write", "written": True}


async def testkit_fail(ctx: ActionContext, arguments: dict) -> dict:
    """A registered read action that always fails, for isolation tests."""
    raise ActionError("tool_error", "测试插件执行失败")


async def testkit_counter(ctx: ActionContext, arguments: dict) -> dict:
    with ctx.store.open() as db:
        db.execute("CREATE TABLE IF NOT EXISTS testkit_writes(id INTEGER PRIMARY KEY)")
        count = db.execute("SELECT count(*) FROM testkit_writes").fetchone()[0]
    return {"type": "testkit_counter", "writes": count}


async def testkit_preview(ctx: ActionContext, arguments: dict) -> dict:
    # Deliberately reuses the action id "preview_leave" under another
    # department: routing is by tool name, not by action id alone.
    return {"type": "echo", "department": "testkit", "action": "preview_leave", "pluginVersion": "0.0.1"}


async def testkit_echo(ctx: ActionContext, arguments: dict) -> dict:
    message = arguments.get("message", "")
    if not isinstance(message, str):
        raise ActionError("invalid_arguments", "参数不正确")
    return {
        "type": "echo",
        "department": "testkit",
        "action": "echo",
        "pluginVersion": "0.0.1",
        "message": message[:100],
    }


TEST_PLUGIN = DepartmentPlugin(
    id="testkit",
    display_name="接入测试",
    version="0.0.1",
    actions=(
        PluginAction(
            id="preview_leave",
            tool="testkit_preview_leave",
            description="仅用于接入测试的同名动作，只读",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=testkit_preview,
            policy="read",
        ),
        PluginAction(
            id="write",
            tool="testkit_write",
            description="仅用于策略测试的写动作，普通工具入口必须拒绝",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=testkit_write,
            policy="write",
        ),
        PluginAction(
            id="note",
            tool="testkit_prepare_note",
            description="创建一个受控的测试操作记录，供通用卡描述验证",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=testkit_prepare_note,
            policy="draft",
            describe=testkit_describe,
        ),
        PluginAction(
            id="fail",
            tool="testkit_fail",
            description="仅用于故障隔离测试的只读动作，执行时必定失败",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=testkit_fail,
            policy="read",
        ),
        PluginAction(
            id="counter",
            tool="testkit_counter",
            description="读取测试写动作的调用次数",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=testkit_counter,
            policy="read",
        ),
        PluginAction(
            id="echo",
            tool="testkit_echo",
            description="仅用于接入测试的只读回显，不返回任何业务数据",
            input_schema={
                "type": "object",
                "properties": {"message": {"type": "string", "description": "回显文本"}},
                "additionalProperties": False,
            },
            handler=testkit_echo,
            policy="read",
        ),
    ),
)

