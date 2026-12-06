"""Safe identifiers carried across Avatar2 conversation compactions."""
from __future__ import annotations

import json
import re

_KEYS = {"loaded_departments": "loadedDepartments", "operation_ids": "operationIds", "leave_ids": "leaveIds"}
_ANCHOR = re.compile(r"\[AVATAR2_STATE\](.*?)\[/AVATAR2_STATE\]", re.DOTALL)
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{1,79}")
SUMMARY_START = (
    "[CONVERSATION SUMMARY - The following summarizes the earlier part of our conversation]"
)
SUMMARY_END = "[END SUMMARY - Recent messages follow]"


def _object(text):
    if isinstance(text, str):
        try:
            value = json.loads(text)
        except (ValueError, RecursionError):
            return {}
        return value if isinstance(value, dict) else {}
    return {}


def _identifiers(values):
    if not isinstance(values, (list, tuple)):
        return []
    return list(dict.fromkeys(
        value for value in values if isinstance(value, str) and _SAFE_ID.fullmatch(value)
    ))


def extract_avatar2_state(messages, previous_summary=None) -> dict:
    state = {key: {} for key in _KEYS}
    pending = {}

    def add(key, *values):
        state[key].update(dict.fromkeys(_identifiers(values)))

    def merge_summary(summary):
        if not isinstance(summary, str):
            return
        anchor = list(_ANCHOR.finditer(summary.rstrip()))
        if anchor and anchor[-1].end() == len(summary.rstrip()):
            data = _object(anchor[-1].group(1))
            for key, label in _KEYS.items():
                add(key, *_identifiers(data.get(label)))

    merge_summary(previous_summary)
    for message in messages:
        content = message.get("content")
        if isinstance(content, str):
            if (message.get("role") == "user" and content.startswith(SUMMARY_START + "\n\n")
                    and content.endswith("\n\n" + SUMMARY_END)):
                merge_summary(content[len(SUMMARY_START):-len(SUMMARY_END)])
            continue
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            kind = block.get("type")
            if kind == "tool_use" and block.get("name") == "load_department_tools":
                args, call_id = block.get("input"), block.get("id")
                if isinstance(args, dict) and isinstance(call_id, str):
                    pending[call_id] = args.get("department")
            if kind != "tool_result":
                continue
            call_id = block.get("tool_use_id")
            department = pending.pop(call_id, None) if isinstance(call_id, str) else None
            if block.get("is_error"):
                continue
            add("loaded_departments", department)
            result = block.get("content")
            texts = [result] if isinstance(result, str) else [
                item.get("text") for item in result if isinstance(item, dict) and item.get("type") == "text"
            ] if isinstance(result, list) else []
            for text in texts:
                payload = _object(text)
                card = payload.get("uiCard")
                add("operation_ids", payload.get("operationId"),
                    card.get("operationId") if isinstance(card, dict) else None)
                add("leave_ids", payload.get("leaveId"))
    return {key: list(values) for key, values in state.items()}


def append_state_anchor(summary, state) -> str:
    clean = _ANCHOR.sub("", summary).rstrip()
    payload = {label: _identifiers(state.get(key)) for key, label in _KEYS.items()}
    if not any(payload.values()):
        return clean if clean != summary.rstrip() else summary
    separator = "\n\n" if clean else ""
    return clean + separator + "[AVATAR2_STATE]" + json.dumps(payload, separators=(",", ":")) + "[/AVATAR2_STATE]"

