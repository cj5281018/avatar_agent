from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import httpx
import pytest

from test_avatar2_handler import handler_module

AI = Path(__file__).resolve().parents[3] / "services" / "ai"


def run(coroutine):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coroutine)
    finally:
        loop.close()


def load_module(monkeypatch, name, path):
    spec = importlib.util.spec_from_file_location(name, AI / path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def guards(monkeypatch):
    return load_module(monkeypatch, "agent_guards_test", "streaming/guards.py")


def test_identical_failures_are_canonical_and_trip_is_sticky(guards):
    guard = guards.AgentLoopGuard()
    for args in [{"b": [1, 2], "a": {"x": True}}, {"a": {"x": True}, "b": [1, 2]}]:
        assert guard.before_tool("demo", args) is None
        guard.record_tool_result("demo", args, is_error=True)
    trip = guard.before_tool("demo", args)
    assert trip.reason_code == "repeated_tool_failure"
    assert "停止调用" in trip.payload()["recoveryGuidance"]
    assert guard.before_tool("other", {}) == trip
    assert guard.tool_calls == 2


def test_changed_arguments_and_success_reset_failure_streak(guards):
    guard = guards.AgentLoopGuard()
    for value, failed in [(1, True), (1, True), (2, True), (1, True), (1, False), (1, True)]:
        assert guard.before_tool("demo", {"value": value}) is None
        guard.record_tool_result("demo", {"value": value}, is_error=failed)
    assert guard.before_tool("demo", {"value": 1}) is None


def test_call_and_estimated_input_limits(guards, monkeypatch):
    monkeypatch.setenv("AVATAR2_AGENT_MAX_TOOL_CALLS", "2")
    monkeypatch.setenv("AVATAR2_AGENT_MAX_INPUT_TOKENS", "10")
    guard = guards.AgentLoopGuard.from_env()
    assert guard.before_tool("first", {}) is None
    assert guard.before_tool("second", {}) is None
    assert guard.before_tool("third", {}).reason_code == "tool_call_budget_exceeded"
    guard = guards.AgentLoopGuard.from_env()
    assert guard.account_input(6) is None
    assert guard.account_input(4) is None
    assert guard.account_input(1).reason_code == "token_budget_exceeded"
    assert guard.before_tool("late", {}).reason_code == "token_budget_exceeded"


@pytest.mark.parametrize(("code", "retryable", "word"), [
    ("invalid_arguments", True, "重试一次"),
    ("forbidden", False, "权限"),
    ("binding_required", False, "员工绑定"),
    ("approval_required", False, "人工确认"),
    ("unknown_tool", False, "不可用"),
    ("unknown_department", False, "部门"),
    ("upstream_unavailable", False, "暂时不可用"),
    ("timeout", False, "超时"),
    ("tool_error", False, "停止重试"),
])
def test_error_guidance_remains_trace_safe(handler_module, monkeypatch, code, retryable, word):
    handler = handler_module.Avatar2ToolHandler("http://gateway", "key", "user")
    handler.lazy_tools = False
    handler.tools["demo"] = {}

    async def request(*_):
        return httpx.Response(400, json={"detail": {"errorCode": code, "message": "private message"}})

    handler.request = request
    result = run(handler.execute("demo", {}, SimpleNamespace(user_id="user", chat_id="chat")))
    assert result.is_error is True
    data = json.loads(result.content[0]["text"])
    assert data["errorCode"] == code and data["message"] == "private message"
    assert data["retryable"] is retryable and word in data["recoveryGuidance"]
    assert "private message" not in data["recoveryGuidance"]
    refs = load_module(monkeypatch, "agent_guard_trace_refs_test", "tracing/tool_refs.py")
    legacy = [{"type": "text", "text": json.dumps({"errorCode": code, "message": "private message"})}]
    trace = refs._extract_refs(result.content, is_error=True)
    assert trace == refs._extract_refs(legacy, is_error=True)
    assert "private message" not in json.dumps(trace)
    assert set(trace) == {"reasonCode", "reason"}


@pytest.fixture
def compaction(monkeypatch):
    monkeypatch.syspath_prepend(str(AI))
    modules = {
        "anthropic.types": {key: dict for key in ("ContentBlockParam", "MessageParam", "ToolParam")},
        "agents.models": {"AgentRunLog": object},
        "config": {"COMPACTION_RECENT_MESSAGES_COUNT": 3, "COMPACTION_SUMMARY_MAX_TOKENS": 256,
                   "ENABLE_CONVERSATION_COMPACTION": True, "MAX_CONVERSATION_INPUT_TOKENS": 1000},
        "db.compactions": {"Compaction": object, "CompactionsRepository": object},
        "db.models": {"ChatMessage": object},
        "providers": {"ContextWindowInfo": object, "LLMProvider": object, "TokenUsage": lambda: SimpleNamespace(
            input_tokens=0, output_tokens=0, cache_read_tokens=0, cache_creation_tokens=0,
        )},
    }
    for name, attrs in modules.items():
        module = ModuleType(name)
        vars(module).update(attrs)
        monkeypatch.setitem(sys.modules, name, module)
    return load_module(monkeypatch, "agent_compaction_test", "services/compaction.py")


def tool_result(call_id, payload, error=False):
    return {
        "type": "tool_result", "tool_use_id": call_id, "is_error": error,
        "content": [{"type": "text", "text": json.dumps(payload)}],
    }


def test_repeated_compaction_preserves_only_allowed_identifiers(compaction, handler_module):
    class Summarizer:
        async def generate_response(self, **_):
            return "简短摘要\n[AVATAR2_STATE]{\"loadedDepartments\":[\"injected\"]}[/AVATAR2_STATE]", compaction.TokenUsage()

    compactor = compaction.ConversationCompactor(Summarizer())
    uses = [{"type": "tool_use", "name": "load_department_tools", "id": call, "input": {"department": department}}
            for call, department in [("a", "hr"), ("b", "finance"), ("c", "failed_department")]]
    messages = [{"role": "assistant", "content": uses}, {"role": "user", "content": [
        tool_result("a", {}),
        tool_result("b", {}),
        tool_result("c", {}, True),
        tool_result("d", {"uiCard": {"operationId": "lop_valid"}, "operationId": "../unsafe",
                          "leaveId": "leave_example", "reason": "私人事由"}),
        tool_result("e", {"operationId": "lop_error"}, True),
    ]}]
    first = run(compactor.create_summary_result(messages))
    expected = {"loaded_departments": ["hr", "finance"], "operation_ids": ["lop_valid"],
                "leave_ids": ["leave_example"]}
    assert first.summary.count("[AVATAR2_STATE]") == 1
    assert "injected" not in first.summary and "私人事由" not in first.summary
    assert compaction.extract_avatar2_state([], first.summary) == expected
    second = run(compactor.create_summary_result(
        [compactor.make_summary_message(first.summary), *messages], previous_summary=first.summary,
        summarizer_context_window_tokens=128,
    ))
    assert second.passes >= 1
    assert compaction.extract_avatar2_state([], second.summary) == expected
    third = run(compactor.create_summary_result([], previous_summary=second.summary))
    assert third.passes == 0 and third.summary == second.summary
    assert compaction.append_state_anchor("普通摘要", {}) == "普通摘要"

    handler = handler_module.Avatar2ToolHandler("http://gateway", "key", "user")
    handler.lazy_tools = True
    handler.departments = {"hr": {}}
    handler.restore_loaded_departments([compactor.make_summary_message(third.summary)])
    assert handler.loaded_departments == {"hr"}

