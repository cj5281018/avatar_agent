"""Per-turn budgets and duplicate tool failure detection."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class GuardTrip:
    reason_code: str
    message: str

    def payload(self):
        return {
            "errorCode": self.reason_code, "message": self.message, "retryable": False,
            "recoveryGuidance": "停止调用工具，直接用中文向员工说明原因和已完成的部分，然后结束本轮。",
        }


class AgentLoopGuard:
    def __init__(self, max_identical_failures=2, max_tool_calls=12, max_input_tokens=None):
        self.max_identical_failures = max_identical_failures
        self.max_tool_calls = max_tool_calls
        self.max_input_tokens = max_input_tokens
        self.tool_calls = 0
        self.input_tokens = 0
        self.trip = None
        self._failed_signature = None
        self._failure_count = 0

    @classmethod
    def from_env(cls):
        def limit(name, default, minimum):
            try:
                value = int(os.getenv(name, ""))
            except ValueError:
                return default
            return value if value >= minimum else default

        return cls(
            limit("AVATAR2_AGENT_MAX_IDENTICAL_FAILURES", 2, 1),
            limit("AVATAR2_AGENT_MAX_TOOL_CALLS", 12, 1),
            limit("AVATAR2_AGENT_MAX_INPUT_TOKENS", 0, 0) or None,
        )

    @staticmethod
    def _signature(name, arguments):
        return name, json.dumps(arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    def _stop(self, reason_code, message):
        if self.trip is None:
            self.trip = GuardTrip(reason_code, message)
        return self.trip

    def check_tool(self, name, arguments):
        if self.trip is not None:
            return self.trip
        if self.tool_calls >= self.max_tool_calls:
            return GuardTrip("tool_call_budget_exceeded", "本轮工具调用次数已达上限。")
        if (self._failure_count >= self.max_identical_failures
                and self._failed_signature == self._signature(name, arguments)):
            return GuardTrip("repeated_tool_failure", "同一工具使用相同参数连续失败，已停止重试。")
        return None

    def before_tool(self, name, arguments):
        decision = self.check_tool(name, arguments)
        if decision is not None:
            return self._stop(decision.reason_code, decision.message)
        self.tool_calls += 1
        return None

    def record_tool_result(self, name, arguments, *, is_error):
        if not is_error:
            self._failed_signature = None
            self._failure_count = 0
            return
        signature = self._signature(name, arguments)
        self._failure_count = self._failure_count + 1 if signature == self._failed_signature else 1
        self._failed_signature = signature

    def account_input(self, estimated_tokens):
        if self.max_input_tokens is None:
            return None
        if self.input_tokens + estimated_tokens > self.max_input_tokens:
            decision = GuardTrip("token_budget_exceeded", "本轮输入 Token 预算已用完。")
            if self.trip is None:
                self.trip = decision
            return decision
        self.input_tokens += estimated_tokens
        return None

