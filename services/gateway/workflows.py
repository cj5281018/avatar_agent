"""Durable, department-neutral workflow checkpoints."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, replace
from typing import Any, Awaitable, Callable

from avatar_service.db import now, uid

from .plugins import ActionContext, ActionError

logger = logging.getLogger(__name__)
UNSET = object()
WAITING = {"waiting_input", "waiting_confirmation"}
STEP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")


@dataclass(frozen=True)
class StepOutcome:
    status: str
    output: Any = None
    error_code: str | None = None
    error_message: str | None = None

    @classmethod
    def done(cls, output=None):
        return cls("completed", output)

    @classmethod
    def pause_input(cls, prompt, missing_fields):
        return cls("waiting_input", {"prompt": prompt, "missingFields": list(missing_fields)})

    @classmethod
    def pause_confirm(cls, operation_id, ui_card):
        return cls("waiting_confirmation", {"operationId": operation_id, "uiCard": ui_card})

    @classmethod
    def fail(cls, code, message):
        return cls("failed", error_code=code, error_message=message)


@dataclass(frozen=True)
class StepContext:
    action: ActionContext
    inputs: dict
    outputs: dict
    checkpoint: Any
    idempotency_key: str


@dataclass(frozen=True)
class WorkflowStep:
    id: str
    title: str
    handler: Callable[[StepContext], Awaitable[StepOutcome]]


@dataclass(frozen=True)
class WorkflowDefinition:
    id: str
    department: str
    title: str
    steps: tuple[WorkflowStep, ...]


class WorkflowEngine:
    def __init__(self, store, definitions=(), *, clock=now, step_timeout=60):
        self.store = store
        self.clock = clock
        self.step_timeout = step_timeout
        self.lease_ms = int((step_timeout + 15) * 1000)
        self.definitions = {}
        for definition in definitions:
            self.register(definition)
        with store.open() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS workflow_runs (
                    run_id TEXT PRIMARY KEY, workflow_id TEXT, mode TEXT NOT NULL,
                    user_id TEXT NOT NULL, chat_id TEXT NOT NULL, status TEXT NOT NULL,
                    context_json TEXT NOT NULL, current_step INTEGER NOT NULL,
                    created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workflow_steps (
                    run_id TEXT NOT NULL REFERENCES workflow_runs(run_id) ON DELETE CASCADE,
                    step_index INTEGER NOT NULL, step_id TEXT NOT NULL, title TEXT NOT NULL,
                    status TEXT NOT NULL, idempotency_key TEXT NOT NULL UNIQUE, output_json TEXT,
                    error_code TEXT, error_message TEXT, attempts INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL, PRIMARY KEY (run_id, step_index)
                );
            """)

    def register(self, definition: WorkflowDefinition):
        if (not STEP_ID.fullmatch(definition.id) or definition.id in self.definitions
                or not definition.department or not definition.title.strip()
                or any(not callable(step.handler) for step in definition.steps)):
            raise ValueError("Invalid workflow definition")
        self._validate_plan([(step.id, step.title) for step in definition.steps])
        self.definitions[definition.id] = definition

    @staticmethod
    def _validate_plan(steps):
        if (not 1 <= len(steps) <= 50
                or any(not STEP_ID.fullmatch(step_id) or not title.strip() or len(title) > 160
                       for step_id, title in steps)
                or len({step_id for step_id, _ in steps}) != len(steps)):
            raise ActionError("invalid_workflow_plan", "流程需包含 1 到 50 个标识唯一的有效步骤")

    @staticmethod
    def _json(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False)

    @staticmethod
    def _load(value):
        return json.loads(value) if value is not None else None

    @staticmethod
    def _owned(db, run_id, user_id, chat_id=None):
        run = db.execute("SELECT * FROM workflow_runs WHERE run_id=?", (run_id,)).fetchone()
        if run is None:
            raise ActionError("unknown_workflow_run", "任务不存在", 404)
        if run["user_id"] != user_id or (chat_id is not None and run["chat_id"] != chat_id):
            raise ActionError("forbidden", "无权访问该任务", 403)
        return run

    @staticmethod
    def _steps(db, run_id):
        return db.execute(
            "SELECT * FROM workflow_steps WHERE run_id=? ORDER BY step_index", (run_id,),
        ).fetchall()

    def get(self, run_id, user_id, chat_id=None):
        with self.store.open() as db:
            db.execute("BEGIN")
            run = self._owned(db, run_id, user_id, chat_id)
            steps = self._steps(db, run_id)
        return self._snapshot(run, steps)

    def _snapshot(self, run, steps):
        context = self._load(run["context_json"])
        index = run["current_step"]
        status = run["status"]
        current = steps[index] if index < len(steps) else None
        snapshot = {
            "runId": run["run_id"], "workflowId": run["workflow_id"], "mode": run["mode"],
            "userId": run["user_id"], "chatId": run["chat_id"], "status": status,
            "title": context["title"], "input": context["input"],
            "currentStep": index if current is not None else None,
            "createdAt": run["created_at"], "updatedAt": run["updated_at"],
            "steps": [
                {"index": step["step_index"], "id": step["step_id"], "title": step["title"],
                 "status": step["status"], "output": self._load(step["output_json"]),
                 "errorCode": step["error_code"], "errorMessage": step["error_message"],
                 "attempts": step["attempts"], "updatedAt": step["updated_at"]}
                for step in steps
            ],
        }
        if status in WAITING and current is not None:
            checkpoint = self._load(current["output_json"])
            snapshot.update(checkpoint)
        return snapshot

    def _definition(self, workflow_id):
        definition = self.definitions.get(workflow_id)
        if definition is None:
            raise ActionError("unknown_workflow", "流程定义不可用", 404)
        return definition

    async def start(self, action, *, workflow_id=None, inputs=None, title=None, steps=None):
        if (workflow_id is None) == (steps is None):
            raise ActionError("invalid_workflow_plan", "请选择流程定义或提供动态步骤")
        if not action.chat_id:
            raise ActionError("invalid_workflow_plan", "任务必须关联会话")
        if workflow_id is not None:
            definition = self._definition(workflow_id)
            plan = [(step.id, step.title) for step in definition.steps]
            title = definition.title
        else:
            plan = [(step["id"], step["title"]) for step in steps]
            self._validate_plan(plan)
            title = title or "动态任务"
        mode = "defined" if workflow_id is not None else "dynamic"
        stamp, run_id = self.clock(), uid("wfr")
        context = {"input": inputs or {}, "title": title, "employeeId": self._employee(action)}
        encoded = self._encode_input(context)
        with self.store.open() as db:
            db.execute("""INSERT INTO workflow_runs VALUES (?,?,?,?,?,?,?,?,?,?)""",
                       (run_id, workflow_id, mode, action.user_id, action.chat_id,
                        "pending", encoded, 0, stamp, stamp))
            db.executemany("""INSERT INTO workflow_steps
                (run_id,step_index,step_id,title,status,idempotency_key,attempts,updated_at)
                VALUES (?,?,?,?,'pending',?,0,?)""",
                ((run_id, i, step_id, label, f"{run_id}:{i}", stamp)
                 for i, (step_id, label) in enumerate(plan)))
        if mode == "dynamic":
            return self.get(run_id, action.user_id, action.chat_id)
        return await self.resume(run_id, action.user_id, None, action=action)

    @staticmethod
    def _employee(action):
        return dict(action.employee or {}).get("id")

    def _encode_input(self, context):
        try:
            return self._json(context)
        except (TypeError, ValueError, RecursionError):
            raise ActionError("invalid_workflow_input", "任务输入必须是有效的 JSON") from None

    async def resume(self, run_id, user_id, patch, *, action, chat_id=None, step_output=UNSET,
                     advance=False, pause=None, expected_step=None):
        chat_id = chat_id if chat_id is not None else action.chat_id
        if action.user_id != user_id:
            raise ActionError("forbidden", "无权访问该任务", 403)
        while True:
            with self.store.open() as db:
                db.execute("BEGIN IMMEDIATE")
                run = self._owned(db, run_id, user_id, chat_id)
                context = self._load(run["context_json"])
                if self._employee(action) != context["employeeId"]:
                    raise ActionError("forbidden", "无权访问该任务", 403)
                steps = self._steps(db, run_id)
                if run["status"] == "completed":
                    return self._snapshot(run, steps)
                index = run["current_step"]
                while index < len(steps) and steps[index]["status"] == "completed":
                    index += 1
                if expected_step is not None and index != expected_step:
                    raise ActionError("workflow_step_changed", "任务已推进，请读取最新进度", 409)
                stamp = self.clock()
                if index == len(steps):
                    self._set_run(db, run_id, "completed", index, run["context_json"], stamp)
                    return self._snapshot(self._owned(db, run_id, user_id), steps)
                step = steps[index]
                if step["status"] == "running" and stamp - step["updated_at"] < self.lease_ms:
                    raise ActionError("workflow_busy", "任务步骤正在执行，请稍后重试", 409)
                if patch:
                    context["input"].update(patch)
                encoded = self._encode_input(context)
                if run["mode"] == "dynamic":
                    self._dynamic(db, run, step, len(steps), encoded, stamp, step_output, advance, pause)
                    return self._snapshot(self._owned(db, run_id, user_id), self._steps(db, run_id))
                if step_output is not UNSET or advance or pause is not None:
                    raise ActionError("invalid_workflow_input", "声明式流程由注册步骤产生结果")
                definition = self._definition(run["workflow_id"])
                if [item.id for item in definition.steps] != [item["step_id"] for item in steps]:
                    raise ActionError("workflow_definition_changed", "流程定义已变更，无法恢复该任务", 409)
                attempt = step["attempts"] + 1
                db.execute("""UPDATE workflow_steps SET status='running', attempts=?, updated_at=?,
                            error_code=NULL,error_message=NULL WHERE run_id=? AND step_index=?""",
                           (attempt, stamp, run_id, index))
                self._set_run(db, run_id, "running", index, encoded, stamp)
            step_context = StepContext(
                replace(action, chat_id=run["chat_id"]), context["input"],
                {item["step_id"]: self._load(item["output_json"])
                 for item in steps if item["status"] == "completed"},
                self._load(step["output_json"]), step["idempotency_key"],
            )
            try:
                outcome = await asyncio.wait_for(definition.steps[index].handler(step_context), self.step_timeout)
                if (not isinstance(outcome, StepOutcome)
                        or outcome.status not in WAITING | {"completed", "failed"}
                        or (outcome.status in WAITING and not isinstance(outcome.output, dict))):
                    raise TypeError("Invalid StepOutcome")
                output = self._json(outcome.output) if outcome.status != "failed" else step["output_json"]
            except asyncio.CancelledError:
                failure = StepOutcome.fail("workflow_interrupted", "步骤已中断，可以重试")
                self._finish(run_id, index, attempt, len(steps), encoded, failure, step["output_json"])
                raise
            except asyncio.TimeoutError:
                outcome = StepOutcome.fail("workflow_step_timeout", "步骤执行超时，可以重试")
                output = step["output_json"]
            except ActionError as error:
                outcome = StepOutcome.fail(error.code, error.message)
                output = step["output_json"]
            except Exception:
                logger.exception("Workflow step failed: %s/%s", run_id, step["step_id"])
                outcome = StepOutcome.fail("workflow_step_error", "步骤执行失败，可以重试")
                output = step["output_json"]
            self._finish(run_id, index, attempt, len(steps), encoded, outcome, output)
            if outcome.status != "completed" or index + 1 == len(steps):
                return self.get(run_id, user_id, chat_id)
            patch = None
            expected_step = None

    @staticmethod
    def _set_run(db, run_id, status, index, encoded, stamp):
        db.execute("""UPDATE workflow_runs SET status=?,current_step=?,context_json=?,updated_at=?
                      WHERE run_id=?""", (status, index, encoded, stamp, run_id))

    def _write_outcome(self, db, run_id, index, count, encoded, stamp, outcome, output):
        db.execute("""UPDATE workflow_steps SET status=?,output_json=?,error_code=?,error_message=?,updated_at=?
                      WHERE run_id=? AND step_index=?""",
                   (outcome.status, output, outcome.error_code, outcome.error_message, stamp, run_id, index))
        status = outcome.status
        if status == "completed":
            index += 1
            status = "completed" if index == count else "pending"
        self._set_run(db, run_id, status, index, encoded, stamp)

    def _finish(self, run_id, index, attempt, count, encoded, outcome, output):
        with self.store.open() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT status,attempts FROM workflow_steps
                                WHERE run_id=? AND step_index=?""", (run_id, index)).fetchone()
            if row["status"] != "running" or row["attempts"] != attempt:
                raise ActionError("workflow_step_changed", "任务已由其他执行者恢复", 409)
            self._write_outcome(db, run_id, index, count, encoded, self.clock(), outcome, output)

    def _dynamic(self, db, run, step, count, encoded, stamp, step_output, advance, pause):
        run_id, index = run["run_id"], step["step_index"]
        if pause is not None:
            if advance or step_output is not UNSET or pause.status not in WAITING:
                raise ActionError("invalid_workflow_input", "暂停和提交步骤结果必须分开")
            outcome, output = pause, self._encode_input(pause.output)
        elif advance:
            output = None if step["status"] in WAITING else step["output_json"]
            if step_output is not UNSET:
                output = self._encode_input(step_output)
            outcome = StepOutcome.done()
        elif step_output is not UNSET:
            outcome, output = StepOutcome("pending"), self._encode_input(step_output)
        else:
            self._set_run(db, run_id, step["status"], index, encoded, stamp)
            return
        db.execute("UPDATE workflow_steps SET attempts=attempts+1 WHERE run_id=? AND step_index=?",
                   (run_id, index))
        self._write_outcome(db, run_id, index, count, encoded, stamp, outcome, output)

