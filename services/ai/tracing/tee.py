"""Model-call tap and run lifecycle around the chat stream.

The agent loop in ``streaming/generate.py`` is left untouched. Instead the
router wraps the stream it already receives with an async generator that reads
the SSE frames the loop emits, records one span per provider call, and closes
the run when the stream ends.

Anything observed that *should* have been recorded but could not be parsed or
persisted marks the run as capture-degraded immediately. Protocol frames the
tap does not care about are ignored, so a healthy run stays healthy.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, AsyncIterator

from tracing.sse import sse_event_data, sse_event_type

from tracing.context import ActiveRun, ModelRequest, active_run, bind_run, reset_run, set_model_span
from tracing.recorder import capture_failure, emit
from tracing.writer import build_writer, new_id

logger = logging.getLogger(__name__)

_NON_TERMINAL_FAILURES = {"stream_error", "save_error"}


class TapFailure(RuntimeError):
    """Data was expected to be recorded but could not be interpreted."""

    def __init__(self, category: str) -> None:
        super().__init__(category)
        self.category = category


class _TapState:
    def __init__(self, started_at: float) -> None:
        self.started_at = started_at
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.model_duration_ms = 0
        self.turn_first_text_ms: int | None = None
        self.model_span: str | None = None
        self.model_started_at: float | None = None
        self.model_name: str | None = None
        self.input_tokens = 0
        self.output_tokens = 0
        self.tool_requests = 0
        self.model_calls = 0
        self.first_text_ms: int | None = None
        self.stream_error: str | None = None

    def reset_model(self) -> None:
        self.model_span = None
        self.model_started_at = None
        self.input_tokens = 0
        self.output_tokens = 0


async def _close_model_span(state: _TapState, *, status: str = "ok", ended_at: float | None = None) -> None:
    if state.model_span is None or state.model_started_at is None:
        return
    duration_ms = int(((time.monotonic() if ended_at is None else ended_at) - state.model_started_at) * 1000)
    payload = {
        "model": state.model_name,
        "durationMs": duration_ms,
        "inputTokens": state.input_tokens,
        "outputTokens": state.output_tokens,
        "status": status,
        "callIndex": state.model_calls,
    }
    # Only measured when the provider streamed text that could actually be
    # shown; an empty delta is not "first visible text".
    if state.first_text_ms is not None:
        payload["firstTextMs"] = state.first_text_ms
    span_id = state.model_span
    state.total_input_tokens += state.input_tokens
    state.total_output_tokens += state.output_tokens
    state.model_duration_ms += duration_ms
    state.reset_model()
    await emit(
        "model.completed" if status == "ok" else "model.failed",
        payload,
        span_id=span_id,
    )


def _usage_totals(message: Any) -> tuple[int, int]:
    if not isinstance(message, dict):
        return 0, 0
    usage = message.get("usage") or {}
    if not isinstance(usage, dict):
        return 0, 0
    return int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)


def _parse_message_frame(raw: str) -> dict[str, Any]:
    data_text = sse_event_data(raw)
    if not data_text:
        raise TapFailure("malformed_message")
    try:
        event = json.loads(data_text)
    except ValueError as exc:
        raise TapFailure("malformed_message") from exc
    if not isinstance(event, dict):
        raise TapFailure("malformed_message")
    return event


def _record_first_text(state: _TapState, text: Any) -> None:
    if state.first_text_ms is not None or state.model_started_at is None:
        return
    if not isinstance(text, str) or not text.strip():
        return
    now = time.monotonic()
    state.first_text_ms = int((now - state.model_started_at) * 1000)
    if state.turn_first_text_ms is None:
        state.turn_first_text_ms = int((now - state.started_at) * 1000)


async def _start_model(state: _TapState, request: ModelRequest | None, model=None) -> None:
    state.model_span = new_id()
    state.model_name = model or (request.model if request else None)
    state.model_started_at = request.started if request else time.monotonic()
    state.model_calls += 1
    state.first_text_ms = None
    set_model_span(state.model_span)
    payload = {"model": state.model_name, "callIndex": state.model_calls}
    if request:
        payload["startedAt"] = request.timestamp
    await emit("model.started", payload, span_id=state.model_span)


async def _close_unclaimed(state: _TapState, *, all_pending=False) -> None:
    run = active_run()
    while run and run.model_requests:
        request = run.model_requests[0]
        if request.failed_at is None and not all_pending:
            break
        run.model_requests.pop(0)
        await _start_model(state, request)
        await _close_model_span(state, status="error", ended_at=request.failed_at)


async def _inspect(raw: str, state: _TapState) -> None:
    """Record one frame. Raises ``TapFailure`` when data cannot be interpreted."""
    kind = sse_event_type(raw)
    data_text = sse_event_data(raw)

    if kind in _NON_TERMINAL_FAILURES:
        # The frame itself is known to be an error, so the turn fails even when
        # its payload cannot be parsed; the capture is degraded at the same time
        # instead of hiding one of the two facts.
        state.stream_error = "model_stream_error"
        if data_text:
            try:
                payload = json.loads(data_text)
                if not isinstance(payload, dict):
                    raise TapFailure("malformed_error")
            except ValueError as exc:
                await emit("run.error", {"reasonCode": "model_stream_error"})
                raise TapFailure("malformed_error") from exc
        await _close_model_span(state, status="error")
        await _close_unclaimed(state, all_pending=True)
        # The provider's raw message is not stored: it can echo upstream
        # response bodies. The category plus the user-visible label is enough.
        await emit("run.error", {"reasonCode": "model_stream_error"})
        return

    if kind != "message":
        # steering, save_message, compaction, end_of_stream and other protocol
        # frames are not trace steps; observing them is expected.
        return

    event = _parse_message_frame(raw)
    event_type = event.get("type")

    if event_type == "message_start":
        await _close_model_span(state, status="error")
        message = event.get("message") or {}
        if not isinstance(message, dict):
            raise TapFailure("malformed_message_start")
        await _close_unclaimed(state)
        run = active_run()
        request = run.model_requests.pop(0) if run and run.model_requests else None
        model = message.get("model")
        await _start_model(state, request, model if isinstance(model, str) else None)
        state.input_tokens, state.output_tokens = _usage_totals(message)
    elif event_type == "content_block_start":
        block = event.get("content_block") or {}
        if isinstance(block, dict) and block.get("type") == "tool_use":
            state.tool_requests += 1
        elif isinstance(block, dict) and block.get("type") == "text":
            _record_first_text(state, block.get("text"))
    elif event_type == "content_block_delta":
        delta = event.get("delta") or {}
        if not isinstance(delta, dict):
            raise TapFailure("malformed_delta")
        if delta.get("type") == "text_delta":
            _record_first_text(state, delta.get("text"))
    elif event_type == "message_delta":
        usage = event.get("usage") or {}
        if isinstance(usage, dict):
            if usage.get("input_tokens") is not None:
                state.input_tokens = int(usage["input_tokens"])
            if usage.get("output_tokens") is not None:
                state.output_tokens = int(usage["output_tokens"])
    elif event_type == "message_stop":
        await _close_model_span(state, status="ok")


async def traced_turn(
    stream: AsyncIterator[str],
    *,
    chat_id: str,
    user_id: str,
    user_message_id: str | None,
    model_name: str | None,
) -> AsyncIterator[str]:
    """Wrap a chat stream so the turn is recorded while it is delivered."""
    started = time.monotonic()
    pool_writer = None
    try:
        from db.connection import get_db_pool

        pool_writer = build_writer(await get_db_pool())
    except Exception:
        logger.exception("Trace writer unavailable; continuing without tracing")

    run: ActiveRun | None = None
    if pool_writer is not None:
        run = await pool_writer.start_run(
            chat_id=chat_id,
            user_id=user_id,
            user_message_id=user_message_id,
            model_name=model_name,
        )

    if run is None:
        async for chunk in stream:
            yield chunk
        return

    token = bind_run(run)
    state = _TapState(started)
    status = "completed"
    error_code: str | None = None

    try:
        await emit(
            "run.started",
            {"model": model_name, "userMessageId": user_message_id},
            span_id=run.run_id,
        )
        async for chunk in stream:
            try:
                await _inspect(chunk, state)
            except TapFailure as failure:
                await capture_failure(run, failure.category)
            except Exception:
                logger.exception("Trace tap failed to inspect an event")
                await capture_failure(run, "inspection_error")
            yield chunk

        if state.stream_error:
            status = "failed"
            error_code = state.stream_error
    except asyncio.CancelledError:
        status = "cancelled"
        raise
    except Exception as exc:
        status = "failed"
        error_code = exc.__class__.__name__
        # Never store the raw exception text: it can contain upstream bodies.
        await _emit_safely(
            "run.error",
            {"reasonCode": "turn_error", "errorCode": exc.__class__.__name__},
            span_id=run.run_id,
        )
        raise
    finally:
        # Make sure a model span interrupted by an error is closed rather than
        # left dangling, so the tree shows an honest failed step.
        try:
            await _close_model_span(state, status="error")
            await _close_unclaimed(state, all_pending=True)
        except Exception:
            logger.exception("Trace tap could not close the model span")
        await _emit_safely(
            "run.finished",
            {
                "status": status,
                "durationMs": int((time.monotonic() - started) * 1000),
                "modelCalls": state.model_calls,
                "toolRequests": state.tool_requests,
                "totalInputTokens": state.total_input_tokens,
                "totalOutputTokens": state.total_output_tokens,
                "modelDurationMs": state.model_duration_ms,
                "firstTextMs": state.turn_first_text_ms,
                "captureStatus": "degraded" if run.degraded else "ok",
            },
            span_id=run.run_id,
        )
        try:
            await run.writer.finish(
                run_id=run.run_id,
                status=status,
                error_code=error_code,
                capture_status="degraded" if run.degraded else "ok",
                capture_error=run.capture_error,
                dropped_events=run.dropped,
            )
        except Exception:
            logger.exception("Trace run %s could not be finalised", run.run_id)
        reset_run(token)


async def _emit_safely(type: str, payload: dict[str, Any], *, span_id: str) -> None:
    try:
        await emit(type, payload, span_id=span_id)
    except Exception:
        logger.exception("Trace event %s could not be emitted", type)


__all__ = ["TapFailure", "traced_turn"]
