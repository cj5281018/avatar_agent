from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

AI = Path(__file__).resolve().parents[3] / "services/ai"


@pytest.fixture
def tracing(monkeypatch):
    monkeypatch.syspath_prepend(str(AI))
    from tracing import context, tee, tool_refs

    spec = importlib.util.spec_from_file_location("offline_traced_handler", AI / "tools/traced_handler.py")
    traced_handler = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(traced_handler)
    return SimpleNamespace(context=context, tee=tee, refs=tool_refs, handler=traced_handler.TracedToolHandler)


def run(coroutine):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coroutine)
    finally:
        loop.close()


def text_payload(data):
    return [{"type": "text", "text": json.dumps(data)}]


def test_generic_operation_refs_and_legacy(tracing):
    refs = tracing.refs._extract_refs
    assert refs(text_payload({
        "type": "leave_preview", "operationId": "lop_top", "uiCard": {"operationId": "note_4-A"},
    }), is_error=False) == {"kind": "ui_card", "operationId": "note_4-A"}
    assert refs(text_payload({"type": "leave_preview", "operationId": "lop_top"}), is_error=False) == {
        "kind": "leave_preview", "operationId": "lop_top",
    }
    assert refs(text_payload({"uiCard": {"operationId": "not/a/path"}}), is_error=False) == {"kind": "ui_card"}
    assert refs(text_payload({"uiCard": {"operationId": "-bad"}, "operationId": "note_good"}), is_error=False) == {
        "kind": "ui_card", "operationId": "note_good",
    }


@pytest.mark.parametrize("code,label", [
    ("forbidden", "当前角色无权执行该动作"),
    ("approval_required", "该动作需要人工确认后执行"),
    ("unknown_department", "部门未知或无权访问"),
    ("unknown_tool", "未知工具"),
])
def test_safe_reason(tracing, code, label):
    result = tracing.refs._extract_refs(text_payload({
        "errorCode": code, "message": "private upstream details", "operationId": "private_ref",
    }), is_error=True)
    assert result == {"reasonCode": code, "reason": label}


class MemoryWriter:
    def __init__(self, context):
        self.context = context
        self.events = []
        self.finished = None

    async def start_run(self, **kwargs):
        return self.context.ActiveRun("run", kwargs["chat_id"], kwargs["user_id"], self)

    async def append(self, **event):
        self.events.append(event)
        return True

    async def finish(self, **kwargs):
        self.finished = kwargs


@pytest.mark.parametrize("tool,kind", [
    ("search", "retrieval"), ("skill_search", "skill"), ("load_skill", "skill"),
    ("load_department_tools", "discovery"), ("sample_prepare", "action"),
])
def test_tool_stage(tracing, tool, kind):
    async def execute(*args):
        data = {"uiCard": {"operationId": "note_one"}} if tool == "sample_prepare" else {}
        return SimpleNamespace(content=text_payload(data))

    async def scenario():
        context = tracing.context
        writer = MemoryWriter(context)
        token = context.bind_run(context.ActiveRun("run", "chat", "user", writer))
        try:
            await tracing.handler(SimpleNamespace(execute=execute)).execute(tool, {}, None)
        finally:
            context.reset_run(token)
        started, completed = writer.events
        assert started["payload"]["kind"] == kind
        assert completed["payload"]["toolKind"] == kind
        assert completed["payload"]["kind"] == ("ui_card" if tool == "sample_prepare" else kind)

    run(scenario())


def test_turn_totals_and_ttft(tracing, monkeypatch):
    writer = MemoryWriter(tracing.context)
    connection = ModuleType("db.connection")

    async def get_pool():
        return object()

    connection.get_db_pool = get_pool
    monkeypatch.setitem(sys.modules, "db.connection", connection)
    monkeypatch.setattr(tracing.tee, "build_writer", lambda pool: writer)
    now = [0.0]
    monkeypatch.setattr(tracing.tee, "time", SimpleNamespace(monotonic=lambda: now[0]))
    frames = [
        (0.125, {"type": "message_start", "message": {"usage": {"input_tokens": 10}}}),
        (0.250, {"type": "message_delta", "usage": {"output_tokens": 3}}),
        (0.375, {"type": "message_stop"}),
        (0.500, {"type": "message_start", "message": {"usage": {"input_tokens": 20}}}),
        (0.625, {"type": "content_block_delta", "delta": {"type": "text_delta", "text": " "}}),
        (0.750, {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Visible"}}),
        (0.875, {"type": "message_delta", "usage": {"output_tokens": 7}}),
        (1.000, {"type": "message_stop"}),
    ]

    async def stream():
        for stamp, frame in frames:
            now[0] = stamp
            yield "event: message\ndata: " + json.dumps(frame) + "\n\n"

    async def scenario():
        chunks = [chunk async for chunk in tracing.tee.traced_turn(
            stream(), chat_id="chat", user_id="user", user_message_id=None, model_name="local",
        )]
        assert len(chunks) == len(frames)
        spans = [record["payload"] for record in writer.events if record["type"] == "model.completed"]
        assert "firstTextMs" not in spans[0] and spans[1]["firstTextMs"] == 250
        assert writer.events[-1]["type"] == "run.finished"
        assert writer.events[-1]["payload"] == {
            "status": "completed", "durationMs": 1000, "modelCalls": 2, "toolRequests": 0,
            "captureStatus": "ok", "totalInputTokens": 30, "totalOutputTokens": 10,
            "modelDurationMs": 750, "firstTextMs": 750,
        }
        assert writer.finished["status"] == "completed"

    run(scenario())


@pytest.mark.parametrize("with_start", [True, False])
def test_model_request_timing_before_first_frame(tracing, monkeypatch, with_start):
    writer = MemoryWriter(tracing.context)
    connection = ModuleType("db.connection")

    async def get_pool():
        return object()

    connection.get_db_pool = get_pool
    monkeypatch.setitem(sys.modules, "db.connection", connection)
    monkeypatch.setattr(tracing.tee, "build_writer", lambda pool: writer)
    now = [0.0]
    clock = SimpleNamespace(monotonic=lambda: now[0])
    monkeypatch.setattr(tracing.tee, "time", clock)
    monkeypatch.setattr(tracing.context, "time", clock)

    async def stream():
        now[0] = 1.0
        tracing.context.begin_model_request("local")
        if with_start:
            now[0] = 4.0
            yield 'data: {"type":"message_start","message":{"model":"local"}}\n\n'
            now[0] = 5.0
            yield 'data: {"type":"message_stop"}\n\n'
        else:
            now[0] = 5.0
            yield 'event: stream_error\ndata: {}\n\n'

    async def scenario():
        async for _ in tracing.tee.traced_turn(
            stream(), chat_id="chat", user_id="user", user_message_id=None, model_name="local",
        ):
            pass
        started = next(event for event in writer.events if event["type"] == "model.started")
        completed = next(event for event in writer.events
                         if event["type"] == ("model.completed" if with_start else "model.failed"))
        assert started["span_id"] == completed["span_id"]
        assert started["payload"]["startedAt"]
        assert completed["payload"]["durationMs"] == 4000
        assert writer.events[-1]["payload"]["modelDurationMs"] == 4000

    run(scenario())
