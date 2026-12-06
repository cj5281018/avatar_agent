"""Agent loop generator for the chat streaming pipeline.

Owns ``stream_generator``, the per-iteration event handler, and the message-
content helpers that the agent loop uses to inspect/repair conversation history.
"""

from __future__ import annotations

from tracing.context import begin_model_request, fail_unclaimed_model_request

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass
from typing import cast

from anthropic import MessageStreamEvent
from anthropic.types import (
    ContentBlockParam,
    MessageParam,
    RedactedThinkingBlockParam,
    TextBlockParam,
    TextCitationParam,
    ThinkingBlockParam,
    ToolParam,
    ToolResultBlockParam,
    ToolUseBlockParam,
)

from config import (
    AGENT_MAX_ITERATIONS,
    DEFAULT_MAX_TOKENS,
)
from db.compactions import CompactionsRepository
from db.models import ChatMessage, UserConfiguration
from db.tool_approvals import ToolApproval, ToolApprovalStatus, ToolApprovalType
from db.usage import UsageRepository
from memory import MemoryMode
from providers import LLMProvider, ProviderError
from services.citations import (
    CITATION_INSTRUCTION,
    CitableRef,
    CitationProcessor,
    CitationStreamProcessor,
)
from services.compaction import ConversationCompactor
from services.usage import UsageContext, UsagePurpose, UsageTracker
from streaming.guards import AgentLoopGuard, GuardTrip
from streaming.persist import (
    EndOfStreamReason,
    OAuthRequiredEvent,
    approval_required_event,
    end_of_stream,
    oauth_event,
    parse_tool_call_inputs,
    partial_assistant_message,
    save_error_sse,
    sse_event,
    stream_error_sse,
)
from streaming.run import (
    _CANCEL_CHECK_INTERVAL_SECONDS,
    SteeringQueueEntry,
    close_run_if_steering_empty,
    is_run_cancelled,
    steering_queue_key,
)
from tools import (
    ConnectorToolHandler,
    ToolContext,
    ToolHandler,
    ToolRegistry,
)
from tools.turn_builder import build_turn_tools

logger = logging.getLogger(__name__)

_EMPTY_RESPONSE_RECOVERY_PROMPT = (
    "Continue the original request. If the last result discovered or loaded a tool, "
    "call the appropriate available tool now. Do not stop without either making the "
    "next tool call or giving the user a clear explanation."
)


# ---------------------------------------------------------------------------
# Per-iteration event stream provider (with compaction retry)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CompactionStart:
    """Internal marker emitted before a compaction pass starts."""


@dataclass(frozen=True)
class CompactionEnd:
    """Internal marker emitted after a compaction pass finishes."""


# 模型调用的外层包装：遇到上下文过长时尝试压缩历史，再用压缩后的上下文请求模型。
async def event_stream_with_context_retry(
    turn_tools: list[dict],
    conversation_messages: list[MessageParam],
    llm_provider: LLMProvider,
    chat_user_id: str,
    chat_id: str,
    system_prompt: str,
    compactor: ConversationCompactor,
    latest_compaction_summary: str | None,
    summarizer_context_window_tokens: int,
    model_record_id: str | None = None,
    model_name: str | None = None,
    guard: AgentLoopGuard | None = None,
) -> AsyncIterator[MessageStreamEvent | CompactionStart | CompactionEnd | GuardTrip]:
    """Stream events from the LLM provider with one automatic compaction retry
    on context-overflow errors.

    ``conversation_messages`` is mutated in-place when a compaction retry
    replaces the full history with a compacted version.
    """
    for llm_attempt in range(2):
        tracker = UsageTracker(
            UsageRepository(),
            UsageContext(
                user_id=chat_user_id,
                model_id=model_record_id or llm_provider.model_record_id,
                model_name=model_name or llm_provider.model_name,
                provider_type=llm_provider.provider_type,
                purpose=UsagePurpose.CHAT,
                chat_id=chat_id,
            ),
        )
        provider_messages = conversation_messages
        provider_system_prompt = system_prompt
        citable_index: dict[int, CitableRef] = {}
        if not llm_provider.supports_citations:
            citable_index = CitationProcessor.build_citable_index(conversation_messages)
            if citable_index:
                provider_messages = CitationProcessor.prepare_messages(
                    conversation_messages, citable_index
                )
                provider_system_prompt = (system_prompt or "") + CITATION_INSTRUCTION

        if guard is not None and guard.max_input_tokens is not None:
            token_limit = guard.account_input(
                compactor.estimate_request_tokens(provider_messages, turn_tools, provider_system_prompt)
            )
            if token_limit is not None:
                yield token_limit
                return

        trace_request = begin_model_request(model_name or llm_provider.model_name)
        raw_stream = llm_provider.stream_response(
            prompt="",
            messages=provider_messages,
            tools=turn_tools,
            max_tokens=DEFAULT_MAX_TOKENS,
            system_prompt=provider_system_prompt,
            model=model_name or llm_provider.model_name,
        )
        processed_stream = tracker.wrap_stream(raw_stream)
        if citable_index:
            processed_stream = CitationStreamProcessor(citable_index).process(
                processed_stream
            )

        emitted_event = False
        try:
            async for wrapped_event in processed_stream:
                emitted_event = True
                yield wrapped_event
        except ProviderError as e:
            fail_unclaimed_model_request(trace_request)
            if e.is_context_overflow and llm_attempt == 0 and not emitted_event:
                logger.warning(
                    "Chat %s hit provider context limit; retrying once after forced compaction",
                    chat_id,
                )
                should_emit_progress = (
                    compactor.select_legacy_compaction_split(conversation_messages)
                    is not None
                )
                if should_emit_progress:
                    yield CompactionStart()
                conversation_messages[:] = await compactor.compact_conversation(
                    chat_id,
                    conversation_messages,
                    previous_summary=latest_compaction_summary,
                    summarizer_context_window_tokens=summarizer_context_window_tokens,
                )
                if should_emit_progress:
                    yield CompactionEnd()
                continue
            raise
        finally:
            # The agent loop (stream_generator) stops consuming this generator
            # at message_stop instead of exhausting it, so save() must run in
            # `finally`: an early close unwinds the generator through here and
            # would otherwise drop the captured usage on every turn.
            tracker.save()
        return


# ---------------------------------------------------------------------------
# Message-content helpers
# ---------------------------------------------------------------------------


def message_content_blocks(message: MessageParam) -> list[ContentBlockParam]:
    content = message["content"]
    if isinstance(content, str):
        return []
    return list(cast(Iterable[ContentBlockParam], content))


def tool_use_blocks(message: MessageParam) -> list[ToolUseBlockParam]:
    if message.get("role") != "assistant":
        return []
    return [
        cast(ToolUseBlockParam, block)
        for block in message_content_blocks(message)
        if block["type"] == "tool_use"
    ]


def tool_result_ids(message: MessageParam) -> set[str]:
    if message.get("role") != "user":
        return set()
    return {
        cast(ToolResultBlockParam, block)["tool_use_id"]
        for block in message_content_blocks(message)
        if block["type"] == "tool_result"
    }


def unanswered_tool_calls(messages: list[MessageParam]) -> list[ToolUseBlockParam]:
    answered_ids = {
        tool_result_id
        for message in messages
        for tool_result_id in tool_result_ids(message)
    }
    return [
        tool_use
        for message in messages
        for tool_use in tool_use_blocks(message)
        if tool_use["id"] not in answered_ids
    ]


def latest_intervention_tool_batch_ids(
    messages: list[MessageParam], intervention_tool_call_ids: set[str]
) -> set[str]:
    for message in reversed(messages):
        tool_calls = tool_use_blocks(message)
        tool_call_ids = {tool_call["id"] for tool_call in tool_calls}
        if tool_call_ids & intervention_tool_call_ids:
            return tool_call_ids
    return set()


def _is_tool_result_message(message: MessageParam) -> bool:
    blocks = message_content_blocks(message)
    return (
        message.get("role") == "user"
        and bool(blocks)
        and all(block["type"] == "tool_result" for block in blocks)
    )


def _tool_result_run_end(messages: list[MessageParam], start: int) -> int:
    """Index just past the contiguous run of tool-result user messages at ``start``."""
    end = start
    while end < len(messages) and _is_tool_result_message(messages[end]):
        end += 1
    return end


def resumable_batch_ids_for_interventions(
    messages: list[MessageParam],
    intervention_tool_call_ids: set[str],
) -> set[str]:
    """Tool-call ids of the latest intervention batch, only when that batch is
    still the terminal active turn.

    A batch is terminal when nothing but its own contiguous tool-result messages
    follow it. If a newer user/assistant turn exists, the batch's calls must not
    be resumed: appending their results after the newer turn would emit a
    ``tool`` message that does not directly follow the issuing assistant message,
    and splicing them into the earlier position would diverge from the persisted
    history. Such stale calls are instead marked interrupted by
    ``repair_interrupted_tool_calls`` and the newer turn proceeds.
    """
    batch_ids = latest_intervention_tool_batch_ids(messages, intervention_tool_call_ids)
    if not batch_ids:
        return set()
    for index, message in enumerate(messages):
        if {call["id"] for call in tool_use_blocks(message)} & batch_ids:
            if _tool_result_run_end(messages, index + 1) == len(messages):
                return batch_ids
            return set()
    return set()


def coalesce_adjacent_tool_result_messages(
    messages: list[MessageParam],
) -> list[MessageParam]:
    coalesced: list[MessageParam] = []
    for message in messages:
        blocks = message_content_blocks(message)
        is_tool_result_message = (
            message.get("role") == "user"
            and bool(blocks)
            and all(block["type"] == "tool_result" for block in blocks)
        )
        if is_tool_result_message and coalesced:
            previous_blocks = message_content_blocks(coalesced[-1])
            previous_is_tool_result_message = (
                coalesced[-1].get("role") == "user"
                and bool(previous_blocks)
                and all(block["type"] == "tool_result" for block in previous_blocks)
            )
            if previous_is_tool_result_message:
                coalesced[-1] = {
                    "role": "user", "content": [*previous_blocks, *blocks]
                }
                continue
        coalesced.append(message)
    return coalesced


_INTERRUPTED_TOOL_RESULT_MARKER = (
    "did not complete because the previous response was interrupted"
)


def _interrupted_tool_result(tool_use: ToolUseBlockParam) -> ToolResultBlockParam:
    return ToolResultBlockParam(
        type="tool_result",
        tool_use_id=tool_use["id"],
        content=[
            {
                "type": "text",
                "text": (
                    f"Tool call {tool_use['name']} {_INTERRUPTED_TOOL_RESULT_MARKER}. "
                    "Treat this tool call as failed and retry it if the result is still needed."
                ),
            }
        ],
        is_error=True,
    )


def _joined_result_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        return "\n".join(parts)
    return ""


def strip_synthetic_interrupted_results(
    messages: list[MessageParam],
    tool_call_ids: set[str],
) -> list[MessageParam]:
    """Drop synthetic interrupted-result placeholders for the given tool call ids.

    Keeps exactly one result per ``tool_call_id`` in the conversation: when a
    resumed call's real result is about to be appended, any repair placeholder
    for the same id is removed rather than duplicated. Placeholders only exist
    in-memory (never persisted), so stripping them leaves the DB history intact.
    """
    if not tool_call_ids:
        return messages
    stripped: list[MessageParam] = []
    for message in messages:
        blocks = message_content_blocks(message)
        kept = [
            block
            for block in blocks
            if not (
                block["type"] == "tool_result"
                and block.get("tool_use_id") in tool_call_ids
                and block.get("is_error")
                and _INTERRUPTED_TOOL_RESULT_MARKER
                in _joined_result_text(block.get("content", ""))
            )
        ]
        if len(kept) == len(blocks):
            stripped.append(message)
        elif message.get("role") == "user":
            # A user message emptied by stripping is dropped entirely.
            if kept:
                stripped.append({"role": "user", "content": kept})
        else:
            stripped.append(message)
    return stripped


# 恢复会话时检查历史中的工具请求与回执；对中断留下的缺口补占位回执，待恢复的调用可以保留。
def repair_interrupted_tool_calls(
    messages: list[MessageParam],
    preserve_tool_call_ids: set[str] | None = None,
) -> tuple[list[MessageParam], int]:
    """Insert ToolResultBlockParam placeholders for tool calls whose
    responses were lost (interrupted stream)."""
    repaired: list[MessageParam] = []
    repair_count = 0
    preserved_ids = preserve_tool_call_ids or set()

    for idx, message in enumerate(messages):
        tool_uses = tool_use_blocks(message)
        if not tool_uses:
            repaired.append(message)
            continue

        # A parallel batch can deliver its results across several consecutive
        # user messages (e.g. one call delayed behind an approval), so collect
        # answered ids from the whole contiguous tool-result run rather than only
        # the immediately-next message; checking just the next message would
        # mis-mark an already-answered call as interrupted and inject a duplicate
        # tool result into the next provider request.
        run_end = _tool_result_run_end(messages, idx + 1)
        answered_ids = {
            result_id
            for result_message in messages[idx + 1 : run_end]
            for result_id in tool_result_ids(result_message)
        }
        missing = [
            tool_use
            for tool_use in tool_uses
            if tool_use["id"] not in answered_ids
            and tool_use["id"] not in preserved_ids
        ]

        repaired.append(message)
        if not missing:
            continue

        missing_results = [_interrupted_tool_result(tool_use) for tool_use in missing]
        if answered_ids and run_end > idx + 1:
            # Partially answered batch: fold the failure placeholders into the
            # last result message so the batch stays contiguous.
            last_result_message = messages[run_end - 1]
            content = last_result_message["content"]
            if isinstance(content, list):
                last_result_message = cast(MessageParam, dict(last_result_message))
                last_result_message["content"] = [*content, *missing_results]
                messages[run_end - 1] = last_result_message
                repair_count += len(missing_results)
                continue

        repaired.append({"role": "user", "content": missing_results})
        repair_count += len(missing_results)

    return repaired, repair_count


def drop_empty_assistant_messages(
    messages: list[MessageParam],
) -> list[MessageParam]:
    """Remove assistant messages with no content and no tool_use blocks."""
    kept: list[MessageParam] = []
    for message in messages:
        if message.get("role") == "assistant":
            blocks = message_content_blocks(message)
            has_tool_use = any(b.get("type") == "tool_use" for b in blocks)
            has_content = bool(blocks) and any(
                b.get("type") == "text" and b.get("text") for b in blocks
            )
            if not has_tool_use and not has_content:
                continue
        kept.append(message)
    return kept


def _copy_provider_extras(src: object, dst: dict, keys: tuple[str, ...]) -> None:
    """Copy provider-declared sidecar fields off a Pydantic content_block
    instance onto its persisted TypedDict block."""
    for key in keys:
        value = getattr(src, key, None)
        if value is not None:
            dst[key] = value  # type: ignore[typeddict-unknown-key]


async def active_path_tool_call_ids(messages_repo, chat_id: str) -> set[str]:
    active_path = await messages_repo.get_active_path(chat_id)
    messages = [cast(MessageParam, dict(message.message)) for message in active_path]
    return {tool_use["id"] for tool_use in unanswered_tool_calls(messages)}


def steering_message_event(entry: SteeringQueueEntry) -> str:
    return sse_event(
        "steering_message",
        {
            "queue_entry": entry.to_json(),
            "message": entry.message,
        },
    )


def synthetic_superseded_tool_result(tool_call: ToolUseBlockParam) -> ToolResultBlockParam:
    return ToolResultBlockParam(
        type="tool_result",
        tool_use_id=tool_call["id"],
        content=[
            {
                "type": "text",
                "text": (
                    "This tool call was superseded by a newer user instruction "
                    "before it was executed. Do not execute it retroactively."
                ),
            }
        ],
        is_error=True,
    )


async def _queued_steering_messages(redis_client, chat_id: str) -> list[SteeringQueueEntry]:
    if redis_client is None:
        return []
    raw_entries = await redis_client.lrange(steering_queue_key(chat_id), 0, -1)
    return [SteeringQueueEntry.from_json(raw) for raw in raw_entries]


async def _close_without_steering(redis_client, chat_id: str) -> bool:
    if redis_client is None:
        return True
    return await close_run_if_steering_empty(redis_client, chat_id)


async def _transform_steering_message(
    entry: SteeringQueueEntry, transform
) -> MessageParam:
    if transform is None:
        return cast(MessageParam, entry.message)
    return await transform(entry.message)


def _user_message_text(message: MessageParam) -> str | None:
    content = message.get("content")
    if isinstance(content, str):
        return content.strip() or None
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "text":
                continue
            block_text = block.get("text")
            if isinstance(block_text, str):
                parts.append(block_text)
        text = " ".join(parts).strip()
        return text or None
    return None


def oauth_event_from_approval(approval: ToolApproval) -> OAuthRequiredEvent:
    if (
        approval.tool_call_id is None
        or approval.source_id is None
        or approval.source_type is None
        or approval.provider is None
        or approval.oauth_start_url is None
    ):
        raise ValueError(f"OAuth approval {approval.id} is missing required metadata")
    return oauth_event(
        approval.id,
        approval.tool_call_id,
        approval.tool_name,
        approval.source_id,
        approval.source_type,
        approval.provider,
        approval.oauth_start_url,
    )


# ---------------------------------------------------------------------------
# Prepared chat stream helper
# ---------------------------------------------------------------------------


# 聊天入口准备好会话上下文后，把本次请求交给下方的 stream_generator。
async def prepare_and_stream_chat(
    *,
    chat_id: str,
    redis_client,
    chat_messages: list[ChatMessage],
    messages: list[MessageParam],
    compactor: ConversationCompactor,
    compactions_repo: CompactionsRepository,
    target_provider: LLMProvider,
    initial_tools: list[ToolParam],
    llm_provider: LLMProvider,
    model_record_id: str | None = None,
    model_name: str | None = None,
    chat_user_id: str,
    tool_user_id: str | None = None,
    user_email: str | None = None,
    user_groups: list[str] | None = None,
    user_configuration: UserConfiguration | None = None,
    tool_skip_perm: bool = False,
    system_prompt: str,
    registry: ToolRegistry,
    always_on_handlers: list[ToolHandler],
    connector_handler: ConnectorToolHandler | None,
    loaded_toolsets: set[str],
    memory_provider=None,
    memory_write_key: str | None = None,
    effective_mode=MemoryMode.OFF,
    approvals_repo=None,
    pending_interventions: list[ToolApproval] | None = None,
    max_output_tokens: int = DEFAULT_MAX_TOKENS,
    transform_steering_message=None,
) -> AsyncIterator[str]:
    compaction_started = asyncio.Event()
    continue_compaction = asyncio.Event()
    prepare_task: asyncio.Task | None = None
    start_wait_task: asyncio.Task | None = None
    emitted_compaction_start = False

    async def on_compaction_start() -> None:
        compaction_started.set()
        await continue_compaction.wait()

    try:
        prepare_task = asyncio.create_task(
            compactor.prepare_chat_conversation(
                chat_id=chat_id,
                chat_messages=chat_messages,
                messages=messages,
                compactions_repo=compactions_repo,
                target_provider=target_provider,
                tools=initial_tools,
                system_prompt=system_prompt,
                max_output_tokens=max_output_tokens,
                on_compaction_start=on_compaction_start,
            )
        )
        start_wait_task = asyncio.create_task(compaction_started.wait())
        completed, _ = await asyncio.wait(
            {prepare_task, start_wait_task},
            return_when=asyncio.FIRST_COMPLETED,
        )

        if start_wait_task in completed:
            emitted_compaction_start = True
            try:
                yield sse_event("compaction_start", {})
            finally:
                continue_compaction.set()
        else:
            start_wait_task.cancel()
            await asyncio.gather(start_wait_task, return_exceptions=True)
            start_wait_task = None

        prepared = await prepare_task
        prepare_task = None
        if emitted_compaction_start:
            yield sse_event("compaction_end", {})
        prepared_messages = prepared.messages
        latest_compaction = prepared.latest_compaction
        summarizer_context = prepared.summarizer_context
        logger.info(
            "Resolved context windows for chat %s: model=%s (%s), summarizer=%s (%s)",
            chat_id,
            prepared.model_context.tokens,
            prepared.model_context.source,
            summarizer_context.tokens,
            summarizer_context.source,
        )

        original_user_query = None
        for msg in prepared_messages:
            if msg.get("role") == "user":
                content = msg.get("content", "")
                if isinstance(content, str):
                    original_user_query = content
                    break
                if isinstance(content, list):
                    text_parts = [
                        block.get("text", "")
                        for block in content
                        if isinstance(block, dict) and block.get("type") == "text"
                    ]
                    if text_parts:
                        original_user_query = " ".join(text_parts)
                        break

        async for event in stream_generator(
            chat_id,
            redis_client,
            prepared_messages,
            llm_provider,
            chat_user_id,
            tool_user_id=tool_user_id,
            user_email=user_email,
            user_groups=user_groups,
            user_configuration=user_configuration,
            tool_skip_perm=tool_skip_perm,
            system_prompt=system_prompt,
            registry=registry,
            always_on_handlers=always_on_handlers,
            connector_handler=connector_handler,
            loaded_toolsets=loaded_toolsets,
            compactor=compactor,
            latest_compaction_summary=(
                latest_compaction.summary if latest_compaction else None
            ),
            summarizer_context_window_tokens=summarizer_context.tokens,
            memory_provider=memory_provider,
            memory_write_key=memory_write_key,
            effective_mode=effective_mode,
            approvals_repo=approvals_repo,
            pending_interventions=pending_interventions,
            original_user_query=original_user_query,
            model_record_id=model_record_id,
            model_name=model_name,
            transform_steering_message=transform_steering_message,
        ):
            yield event
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.error(
            "Failed to prepare conversation for chat %s: %s",
            chat_id,
            exc,
            exc_info=True,
        )
        yield save_error_sse(exc)
        yield stream_error_sse(exc)
    finally:
        continue_compaction.set()
        pending_tasks = [
            task
            for task in (prepare_task, start_wait_task)
            if task is not None and not task.done()
        ]
        for task in pending_tasks:
            task.cancel()
        if pending_tasks:
            await asyncio.gather(*pending_tasks, return_exceptions=True)


# ---------------------------------------------------------------------------
# The main generator
# ---------------------------------------------------------------------------


async def stream_generator(
    chat_id: str,
    redis_client,
    messages: list[MessageParam],
    llm_provider: LLMProvider,
    chat_user_id: str,
    *,
    tool_user_id: str | None = None,
    user_email: str | None = None,
    user_groups: list[str] | None = None,
    user_configuration=None,
    tool_skip_perm: bool = False,
    system_prompt: str,
    registry: ToolRegistry,
    always_on_handlers: list[ToolHandler],
    connector_handler: ConnectorToolHandler | None,
    loaded_toolsets: set[str],
    compactor: ConversationCompactor,
    latest_compaction_summary: str | None = None,
    summarizer_context_window_tokens: int = 0,
    memory_provider=None,
    memory_write_key: str | None = None,
    effective_mode=MemoryMode.OFF,
    approvals_repo=None,
    pending_interventions: list[ToolApproval] | None = None,
    original_user_query: str | None = None,
    model_record_id: str | None = None,
    model_name: str | None = None,
    transform_steering_message=None,
) -> AsyncIterator[str]:
    """Core agent loop: yields SSE event strings.

    This is the extracted, module-level version of the generator that was
    formerly defined inside ``stream_chat``.  All closure-captured locals are
    now explicit parameters.
    """
    try:
        conversation_messages = messages.copy()
        content_blocks: list[TextBlockParam | ToolUseBlockParam] = []
        content_blocks_finalized = False

        # 用工具调用 ID 关联之前的人工审批。这样恢复同一会话时能找到具体待处理的动作。
        approval_interventions_by_tool_call_id = {
            approval.tool_call_id: approval
            for approval in pending_interventions or []
            if approval.tool_call_id is not None
            and approval.approval_type == ToolApprovalType.APPROVAL
        }
        oauth_interventions_by_tool_call_id = {
            approval.tool_call_id: approval
            for approval in pending_interventions or []
            if approval.tool_call_id is not None
            and approval.approval_type == ToolApprovalType.OAUTH
        }
        unanswered_calls = unanswered_tool_calls(conversation_messages)
        unanswered_ids = {tool_call["id"] for tool_call in unanswered_calls}

        approved_oauth_keys = {
            (approval.source_id, approval.source_type, approval.provider)
            for tool_call_id, approval in oauth_interventions_by_tool_call_id.items()
            if tool_call_id in unanswered_ids
            and approval.status == ToolApprovalStatus.APPROVED
        }
        blocked_oauth = next(
            (
                approval
                for tool_call_id, approval in oauth_interventions_by_tool_call_id.items()
                if tool_call_id in unanswered_ids
                and approval.status == ToolApprovalStatus.PENDING
                and (approval.source_id, approval.source_type, approval.provider)
                not in approved_oauth_keys
            ),
            None,
        )
        blocked_intervention_queue = await _queued_steering_messages(redis_client, chat_id)
        blocked_intervention_queued = (
            blocked_intervention_queue[0] if blocked_intervention_queue else None
        )
        if blocked_oauth is not None and blocked_intervention_queued is None:
            if await _close_without_steering(redis_client, chat_id):
                yield sse_event("oauth_required", oauth_event_from_approval(blocked_oauth))
                yield end_of_stream(
                    EndOfStreamReason.OAUTH_REQUIRED, message="OAuth required"
                )
                return
            blocked_intervention_queue = await _queued_steering_messages(redis_client, chat_id)
            blocked_intervention_queued = (
                blocked_intervention_queue[0] if blocked_intervention_queue else None
            )

        blocked_approvals = [
            approval
            for tool_call_id, approval in approval_interventions_by_tool_call_id.items()
            if tool_call_id in unanswered_ids
            and approval.status == ToolApprovalStatus.PENDING
        ]
        if blocked_approvals and blocked_intervention_queued is None:
            if await _close_without_steering(redis_client, chat_id):
                yield sse_event(
                    "approval_required",
                    approval_required_event(blocked_approvals, tool_use_blocks),
                )
                yield end_of_stream(
                    EndOfStreamReason.APPROVAL_REQUIRED, message="Approval required"
                )
                return
            blocked_intervention_queue = await _queued_steering_messages(redis_client, chat_id)
            blocked_intervention_queued = (
                blocked_intervention_queue[0] if blocked_intervention_queue else None
            )

        if blocked_intervention_queued is not None and (blocked_oauth or blocked_approvals):
            if approvals_repo is None:
                raise ValueError("Tool approvals repository is required")
            blocked_ids = {
                approval.tool_call_id
                for approval in [*blocked_approvals, blocked_oauth]
                if approval is not None and approval.tool_call_id is not None
            }
            superseded_results = [
                synthetic_superseded_tool_result(call)
                for call in unanswered_calls
                if call["id"] in blocked_ids
            ]
            conversation_messages = strip_synthetic_interrupted_results(
                conversation_messages, blocked_ids
            )
            conversation_messages.append(
                {"role": "user", "content": superseded_results}
            )
            for result in superseded_results:
                yield sse_event("message", result)
            yield sse_event(
                "save_message",
                {"role": "user", "content": superseded_results},
            )
            for approval in [*blocked_approvals, blocked_oauth] if blocked_oauth else blocked_approvals:
                if approval is not None:
                    await approvals_repo.update_status(
                        approval.id, ToolApprovalStatus.EXPIRED, chat_user_id
                    )
            for queued in blocked_intervention_queue:
                yield steering_message_event(queued)
                conversation_messages.append(
                    await _transform_steering_message(
                        queued, transform_steering_message
                    )
                )
            blocked_intervention_queued = None
            unanswered_calls = unanswered_tool_calls(conversation_messages)
            unanswered_ids = {tool_call["id"] for tool_call in unanswered_calls}

        intervention_tool_call_ids = set(approval_interventions_by_tool_call_id) | set(
            oauth_interventions_by_tool_call_id
        )
        resumable_batch_ids = resumable_batch_ids_for_interventions(
            conversation_messages, intervention_tool_call_ids
        )
        resumable_tool_calls = [
            tool_call
            for tool_call in unanswered_calls
            if tool_call["id"] in resumable_batch_ids
        ]

        logger.info(
            f"Starting conversation with {len(conversation_messages)} initial messages"
        )

        # Extract the first user message for caching purposes
        original_user_query_final = original_user_query
        if original_user_query_final is None:
            for msg in conversation_messages:
                if msg.get("role") == "user":
                    raw = msg.get("content", "")
                    if isinstance(raw, str):
                        original_user_query_final = raw
                        break
                    elif isinstance(raw, list):
                        parts = [
                            b.get("text", "")
                            for b in raw
                            if isinstance(b, dict) and b.get("type") == "text"
                        ]
                        if parts:
                            original_user_query_final = " ".join(parts)
                            break

        context = ToolContext(
            chat_id=chat_id,
            user_id=tool_user_id,
            user_email=user_email,
            user_groups=user_groups,
            user_configuration=user_configuration,
            original_user_query=original_user_query_final,
            skip_permission_check=tool_skip_perm,
        )
        if blocked_intervention_queue:
            latest_steering = _user_message_text(
                await _transform_steering_message(
                    blocked_intervention_queue[-1], transform_steering_message
                )
            )
            if latest_steering is not None:
                context.original_user_query = latest_steering

        if approvals_repo is None:
            raise ValueError("Tool approvals repository is required")

        for handler in always_on_handlers:
            restore_departments = getattr(handler, "restore_loaded_departments", None)
            if restore_departments is not None:
                restore_departments(conversation_messages)

        assistant_message: MessageParam | None = None
        turn_iterations = 0
        guard = AgentLoopGuard.from_env()
        finish_notice = None
        steering_turns = 0
        max_steering_turns = 8

        async def inject_steering(entries: list[SteeringQueueEntry]):
            nonlocal steering_turns, turn_iterations, guard
            if not entries or steering_turns >= max_steering_turns:
                return
            for entry in entries:
                yield steering_message_event(entry)
                transformed = await _transform_steering_message(
                    entry, transform_steering_message
                )
                conversation_messages.append(transformed)
                query = _user_message_text(transformed)
                if query is not None:
                    context.original_user_query = query
            steering_turns += 1
            turn_iterations = 0
            guard = AgentLoopGuard.from_env()

        # A message accepted immediately before an earlier run stopped is
        # injected before the first new provider request. It was still queued
        # at the same safe boundary as any other follow-up.
        async for steering_event in inject_steering(
            await _queued_steering_messages(redis_client, chat_id)
        ):
            yield steering_event

        # ----- Main agent loop -------------------------------------------------
        model_iteration = 0
        empty_response_retries = 0
        # 一次用户提问可以触发多次模型调用。每次执行工具后，循环带着新增的结果重新请求模型；迭代上限约束单轮用户任务。
        while turn_iterations < AGENT_MAX_ITERATIONS or finish_notice is not None:
            if await is_run_cancelled(redis_client, chat_id):
                logger.info(f"Run cancelled, stopping stream for chat {chat_id}")
                break

            closing_answer = finish_notice is not None
            content_blocks = []
            content_blocks_finalized = False
            parse_errors_by_tool_call_id: dict[str, ToolResultBlockParam] = {}
            if resumable_tool_calls:
                tool_calls = resumable_tool_calls
                resumable_tool_calls = []
                logger.info("Processing %s resumed tool calls", len(tool_calls))
            else:
                turn_iterations += 1
                model_iteration += 1
                logger.info(
                    "Model iteration %s/%s", model_iteration, AGENT_MAX_ITERATIONS
                )
                conversation_messages = coalesce_adjacent_tool_result_messages(
                    conversation_messages
                )
                provider_extras = llm_provider.PERSISTED_BLOCK_EXTRAS

                # 每次请求模型前重新组装工具列表，因此本轮刚加载的工具可以在下一轮出现。
                turn_tools = build_turn_tools(
                    always_on_handlers,
                    connector_handler,
                    loaded_toolsets,
                )

                if closing_answer:
                    turn_tools = []
                logger.info("Sending request to LLM provider")

                # 将工具定义、会话历史、系统提示一起送入模型。返回的是事件流，后面会把片段拼成完整消息。
                stream = event_stream_with_context_retry(
                    turn_tools,
                    conversation_messages,
                    llm_provider,
                    chat_user_id,
                    chat_id,
                    system_prompt,
                    compactor,
                    latest_compaction_summary,
                    summarizer_context_window_tokens,
                    model_record_id=model_record_id,
                    model_name=model_name,
                    guard=guard,
                )

                event_index = 0
                message_stop_received = False
                pending_message_sses: list[str] = []
                message_stream_started = False
                cancelled = False
                last_cancel_check_at = 0.0
                token_limit = None
                async for event in stream:
                    if isinstance(event, GuardTrip):
                        token_limit = event
                        continue
                    if isinstance(event, CompactionStart):
                        yield sse_event("compaction_start", {})
                        continue
                    if isinstance(event, CompactionEnd):
                        yield sse_event("compaction_end", {})
                        continue

                    logger.debug(f"Received event: {event} (index: {event_index})")
                    event_index += 1

                    now = asyncio.get_running_loop().time()
                    if now - last_cancel_check_at >= _CANCEL_CHECK_INTERVAL_SECONDS:
                        last_cancel_check_at = now
                        if await is_run_cancelled(redis_client, chat_id):
                            cancelled = True
                            break

                    if event.type == "message_start":
                        logger.info("Message start received.")

                    if event.type == "content_block_delta":
                        logger.debug(
                            f"Content block delta received at index {event.index}: {event.delta}"
                        )
                        if event.delta.type == "text_delta":
                            if event.index >= len(content_blocks):
                                logger.warning(
                                    f"Received text delta for unknown content block index {event.index}, creating new text block"
                                )
                                content_blocks.append(
                                    TextBlockParam(type="text", text="")
                                )
                            text_block = cast(
                                TextBlockParam, content_blocks[event.index]
                            )
                            text_block["text"] += event.delta.text
                        # 工具参数也会分片到达。先按内容块累积 JSON 文本，等模型输出结束后再统一解析。
                        elif event.delta.type == "input_json_delta":
                            if event.index >= len(content_blocks):
                                logger.warning(
                                    f"Received input JSON delta for unknown content block index {event.index}, creating new tool use block"
                                )
                                content_blocks.append(
                                    ToolUseBlockParam(
                                        type="tool_use", id="", name="", input=""
                                    )
                                )
                            tool_use_block = cast(
                                ToolUseBlockParam, content_blocks[event.index]
                            )
                            tool_use_block["input"] = (
                                cast(str, tool_use_block["input"])
                                + event.delta.partial_json
                            )
                        elif event.delta.type == "thinking_delta":
                            if event.index >= len(content_blocks):
                                logger.warning(
                                    f"Received thinking delta for unknown content block index {event.index}, creating new thinking block"
                                )
                                content_blocks.append(
                                    ThinkingBlockParam(
                                        type="thinking", thinking="", signature=""
                                    )
                                )
                            thinking_block = cast(
                                ThinkingBlockParam, content_blocks[event.index]
                            )
                            thinking_block["thinking"] = (
                                cast(str, thinking_block.get("thinking", ""))
                                + event.delta.thinking
                            )
                        elif event.delta.type == "signature_delta":
                            # Anthropic streams the thinking signature separately
                            # from the block; it is required for multi-turn
                            # continuity, so carry it onto the thinking block.
                            if event.index >= len(content_blocks):
                                logger.warning(
                                    f"Received signature delta for unknown content block index {event.index}, creating new thinking block"
                                )
                                content_blocks.append(
                                    ThinkingBlockParam(
                                        type="thinking", thinking="", signature=""
                                    )
                                )
                            signature_block = cast(
                                ThinkingBlockParam, content_blocks[event.index]
                            )
                            signature_block["signature"] = event.delta.signature
                        elif event.delta.type == "citations_delta":
                            if event.index >= len(content_blocks):
                                logger.warning(
                                    f"Received citations delta for unknown content block index {event.index}, creating new citations block"
                                )
                                content_blocks.append(
                                    TextBlockParam(type="text", text="", citations=[])
                                )
                            text_block = cast(
                                TextBlockParam, content_blocks[event.index]
                            )
                            if (
                                "citations" not in text_block
                                or not text_block["citations"]
                            ):
                                text_block["citations"] = []
                            citations = cast(
                                list[TextCitationParam], text_block["citations"]
                            )
                            citations.append(
                                CitationProcessor.convert_delta_to_param(event.delta)
                            )

                    elif event.type == "content_block_start":
                        if event.content_block.type == "text":
                            logger.info(f"Text block start: {event.content_block.text}")
                            text_block: TextBlockParam = TextBlockParam(
                                type="text", text=event.content_block.text
                            )
                            _copy_provider_extras(
                                event.content_block, text_block, provider_extras
                            )
                            content_blocks.append(text_block)
                        elif event.content_block.type == "tool_use":
                            logger.info(
                                f"Tool use block start: {event.content_block.name} (id: {event.content_block.id})"
                            )
                            tool_block: ToolUseBlockParam = ToolUseBlockParam(
                                type="tool_use",
                                id=event.content_block.id,
                                name=event.content_block.name,
                                input="",
                            )
                            _copy_provider_extras(
                                event.content_block, tool_block, provider_extras
                            )
                            content_blocks.append(tool_block)
                        elif event.content_block.type == "thinking":
                            logger.info("Thinking block start")
                            content_blocks.append(
                                ThinkingBlockParam(
                                    type="thinking",
                                    thinking=event.content_block.thinking,
                                    signature=event.content_block.signature,
                                )
                            )
                        elif event.content_block.type == "redacted_thinking":
                            logger.info("Redacted thinking block start")
                            content_blocks.append(
                                RedactedThinkingBlockParam(
                                    type="redacted_thinking",
                                    data=event.content_block.data,
                                )
                            )
                        else:
                            # Keep provider content block indexes aligned for any
                            # block type we don't model, so later deltas land on
                            # the correct slot instead of synthesizing a bogus
                            # tool_use block with an empty id.
                            logger.info(
                                f"Content block start for unhandled type: {event.content_block.type}"
                            )
                            content_blocks.append(
                                cast(
                                    ContentBlockParam,
                                    dict(event.content_block),
                                )
                            )

                    elif event.type == "citation":
                        logger.info(f"Citation received: {event.citation}")
                    elif event.type == "message_stop":
                        logger.info("Message stop received.")
                        message_stop_received = True

                    event_json = event.to_json(indent=None)
                    event_sse = f"event: message\ndata: {event_json}\n\n"
                    has_substantive_content = any(
                        block["type"] == "tool_use"
                        or (
                            block["type"] == "text"
                            and str(block.get("text", "")).strip()
                        )
                        for block in content_blocks
                    )
                    if not message_stream_started:
                        # Buffer the entire provider envelope until it contains
                        # a tool call or non-whitespace text. Providers commonly
                        # emit an empty text block before stopping; exposing that
                        # envelope would create a duplicate assistant stream when
                        # the empty-response retry below runs.
                        pending_message_sses.append(event_sse)
                        if has_substantive_content:
                            for pending_sse in pending_message_sses:
                                yield pending_sse
                            pending_message_sses.clear()
                            message_stream_started = True
                    else:
                        logger.debug("Yielding event to client: %s", event_json)
                        yield event_sse

                    if message_stop_received:
                        break

                if token_limit is not None:
                    finish_notice = token_limit
                    content_blocks_finalized = True
                    break

                # ----- Per-iteration post-processing --------------------------------
                if cancelled:
                    assistant_message = partial_assistant_message(content_blocks)
                    if assistant_message is not None:
                        conversation_messages.append(assistant_message)
                        yield f"event: save_message\ndata: {json.dumps(assistant_message)}\n\n"
                    break

                tool_calls = [b for b in content_blocks if b["type"] == "tool_use"]
                has_text = any(
                    b["type"] == "text" and str(b.get("text", "")).strip()
                    for b in content_blocks
                )
                if not tool_calls and not has_text:
                    if closing_answer:
                        content_blocks_finalized = True
                        break
                    if empty_response_retries < 1:
                        empty_response_retries += 1
                        logger.warning(
                            "Provider returned an empty response in iteration %s; "
                            "retrying once with a continuation prompt",
                            model_iteration,
                        )
                        conversation_messages.append(
                            {
                                "role": "user", "content": _EMPTY_RESPONSE_RECOVERY_PROMPT
                            }
                        )
                        continue

                    # Preserve the provider's final empty response after the
                    # single recovery attempt has already been exhausted.
                    for pending_sse in pending_message_sses:
                        yield pending_sse
                    pending_message_sses.clear()
                # 解析每个调用的参数，并按 ID 记录解析错误；同批的其他有效调用仍可继续。
                parse_errors = parse_tool_call_inputs(
                    cast(list[ToolUseBlockParam], tool_calls)
                )
                parse_errors_by_tool_call_id = {
                    error["tool_use_id"]: error for error in parse_errors
                }

                assistant_message = {
                    "role": "assistant", "content": content_blocks
                }
                conversation_messages.append(assistant_message)
                yield f"event: save_message\ndata: {json.dumps(assistant_message)}\n\n"
                content_blocks_finalized = True

                # 模型没有要求调用工具时，先检查用户是否追加了指令，再决定是否结束。
                if not tool_calls:
                    if closing_answer:
                        finish_notice = None
                        break
                    logger.info(
                        f"No tool calls in iteration {model_iteration}, checking for steering"
                    )
                    queued = await _queued_steering_messages(redis_client, chat_id)
                    if queued:
                        async for steering_event in inject_steering(queued):
                            yield steering_event
                        continue
                    if await _close_without_steering(redis_client, chat_id):
                        break
                    # An enqueue won the atomic final-check race. Re-enter the
                    # loop and inject it before another provider request.
                    continue

                logger.info(f"Processing {len(tool_calls)} tool calls")

            if await is_run_cancelled(redis_client, chat_id):
                logger.info(f"Run cancelled before tool execution for chat {chat_id}")
                break

            # 先检查连接器凭据。需要登录的工具先进入授权流程，凭据就绪后再处理操作审批。
            # Preflight credentials before asking for user approval. This keeps
            # blocked write tools from showing an approval card before the user
            # has connected the OAuth credential needed to run them.
            # Do not prompt for approval or credentials for calls already blocked.
            parsed_calls = [call for call in tool_calls if call["id"] not in parse_errors_by_tool_call_id]
            preflight_calls = [
                call for call in parsed_calls
                if not closing_answer and guard.check_tool(call["name"], call["input"]) is None
            ]
            preflight_ids = {call["id"] for call in preflight_calls}
            oauth_required: list[ToolApproval] = []
            for tool_call in preflight_calls:
                if tool_call["id"] in parse_errors_by_tool_call_id:
                    continue
                payload = await registry.check_oauth_required(
                    tool_call["name"], tool_call["input"], context
                )
                if payload is None:
                    continue
                oauth_intervention = oauth_interventions_by_tool_call_id.get(
                    tool_call["id"]
                )
                if oauth_intervention is None:
                    oauth_intervention = await approvals_repo.create_pending(
                        chat_id=chat_id,
                        user_id=chat_user_id,
                        tool_name=tool_call["name"],
                        tool_input=tool_call["input"],
                        tool_call_id=tool_call["id"],
                        approval_type=ToolApprovalType.OAUTH,
                        source_id=payload.source_id,
                        source_type=payload.source_type,
                        provider=payload.provider,
                        oauth_start_url=payload.oauth_start_url,
                    )
                    oauth_interventions_by_tool_call_id[tool_call["id"]] = (
                        oauth_intervention
                    )
                elif oauth_intervention.status == ToolApprovalStatus.APPROVED:
                    await approvals_repo.update_status(
                        oauth_intervention.id,
                        ToolApprovalStatus.PENDING,
                        chat_user_id,
                    )
                oauth_required.append(oauth_intervention)

            oauth_required_ids = {approval.tool_call_id for approval in oauth_required}
            if oauth_required and len(preflight_calls) == len(parsed_calls):
                queued_entries = await _queued_steering_messages(redis_client, chat_id)
                if not queued_entries:
                    if await _close_without_steering(redis_client, chat_id):
                        for oauth_intervention in oauth_required:
                            yield sse_event(
                                "oauth_required", oauth_event_from_approval(oauth_intervention)
                            )
                        yield end_of_stream(
                            EndOfStreamReason.OAUTH_REQUIRED, message="OAuth required"
                        )
                        return
                    queued_entries = await _queued_steering_messages(redis_client, chat_id)
                if not queued_entries:
                    for oauth_intervention in oauth_required:
                        yield sse_event(
                            "oauth_required", oauth_event_from_approval(oauth_intervention)
                        )
                    yield end_of_stream(
                        EndOfStreamReason.OAUTH_REQUIRED, message="OAuth required"
                    )
                    return

            # Preflight approval for credentials-ready tools. Existing
            # approved/denied interventions are reused on resume.
            approval_required: list[ToolApproval] = []
            for tool_call in preflight_calls:
                if tool_call["id"] in parse_errors_by_tool_call_id:
                    continue
                # 由工具处理器声明是否需要人工确认。审批关联本次调用 ID，同名工具的不同调用可以有不同审批状态。
                if not registry.requires_approval(tool_call["name"]):
                    continue
                if tool_call["id"] in oauth_required_ids:
                    continue
                approval = approval_interventions_by_tool_call_id.get(tool_call["id"])
                if approval is None:
                    tool_input = tool_call["input"]
                    approval = await approvals_repo.create_pending(
                        chat_id=chat_id,
                        user_id=chat_user_id,
                        tool_name=tool_call["name"],
                        tool_input=tool_input,
                        tool_call_id=tool_call["id"],
                        approval_type=ToolApprovalType.APPROVAL,
                        source_id=tool_input.get("source_id"),
                        source_type=tool_input.get("source_type"),
                    )
                    approval_interventions_by_tool_call_id[tool_call["id"]] = approval
                if approval.status == ToolApprovalStatus.PENDING:
                    approval_required.append(approval)

            def guard_result(tool_call):
                return ToolResultBlockParam(
                    type="tool_result", tool_use_id=tool_call["id"], is_error=True,
                    content=[{"type": "text", "text": json.dumps(finish_notice.payload(), ensure_ascii=False)}],
                )

            tool_results: list[ToolResultBlockParam] = []
            completed_intervention_ids: set[str] = set()
            for tool_call in tool_calls:
                parse_error = parse_errors_by_tool_call_id.get(tool_call["id"])
                if parse_error is not None:
                    tool_results.append(parse_error)
                    continue
                if finish_notice is None:
                    decision = guard.check_tool(tool_call["name"], tool_call["input"])
                    if decision is not None:
                        finish_notice = guard.before_tool(tool_call["name"], tool_call["input"])
                if finish_notice is not None:
                    tool_results.append(guard_result(tool_call))
                    continue
                # A prior call in the batch can reset a duplicate-failure check.
                # Defer such a call to the model's next request, preserving preflight.
                if tool_call["id"] not in preflight_ids:
                    tool_results.append(ToolResultBlockParam(
                        type="tool_result", tool_use_id=tool_call["id"], is_error=True,
                        content=[{"type": "text", "text": "该调用尚未检查权限，请重新判断是否需要调用。"}],
                    ))
                    continue
                normal_intervention = approval_interventions_by_tool_call_id.get(
                    tool_call["id"]
                )
                if (
                    normal_intervention is not None
                    and normal_intervention.status == ToolApprovalStatus.PENDING
                ):
                    continue
                if tool_call["id"] in oauth_required_ids:
                    continue
                if (
                    normal_intervention is not None
                    and normal_intervention.status == ToolApprovalStatus.DENIED
                ):
                    tool_results.append(
                        ToolResultBlockParam(
                            type="tool_result",
                            tool_use_id=tool_call["id"],
                            content=[
                                {
                                    "type": "text",
                                    "text": "The user denied approval for this tool call.",
                                }
                            ],
                            is_error=True,
                        )
                    )
                    completed_intervention_ids.add(normal_intervention.id)
                    continue

                # 实际执行从这里开始。顺着 registry.execute 跳到工具处理器；搜索示例最终进入 SearchToolHandler。
                guard.before_tool(tool_call["name"], tool_call["input"])
                result = await registry.execute(
                    tool_call["name"], tool_call["input"], context
                )
                guard.record_tool_result(
                    tool_call["name"], tool_call["input"], is_error=result.is_error,
                )
                if result.oauth_required is not None:
                    payload = result.oauth_required
                    oauth_intervention = oauth_interventions_by_tool_call_id.get(
                        tool_call["id"]
                    )
                    if oauth_intervention is None:
                        oauth_intervention = await approvals_repo.create_pending(
                            chat_id=chat_id,
                            user_id=chat_user_id,
                            tool_name=tool_call["name"],
                            tool_input=tool_call["input"],
                            tool_call_id=tool_call["id"],
                            approval_type=ToolApprovalType.OAUTH,
                            source_id=payload.source_id,
                            source_type=payload.source_type,
                            provider=payload.provider,
                            oauth_start_url=payload.oauth_start_url,
                        )
                        oauth_interventions_by_tool_call_id[tool_call["id"]] = (
                            oauth_intervention
                        )
                    elif oauth_intervention.status == ToolApprovalStatus.APPROVED:
                        await approvals_repo.update_status(
                            oauth_intervention.id,
                            ToolApprovalStatus.PENDING,
                            chat_user_id,
                        )

                    oauth_required.append(oauth_intervention)
                    continue

                tool_results.append(
                    ToolResultBlockParam(
                        type="tool_result",
                        tool_use_id=tool_call["id"],
                        content=result.content,
                        is_error=result.is_error,
                    )
                )
                if normal_intervention is not None:
                    completed_intervention_ids.add(normal_intervention.id)
                oauth_intervention = oauth_interventions_by_tool_call_id.get(
                    tool_call["id"]
                )
                if oauth_intervention is not None:
                    completed_intervention_ids.add(oauth_intervention.id)

            if finish_notice is not None:
                answered = {result["tool_use_id"] for result in tool_results}
                tool_results.extend(guard_result(call) for call in tool_calls if call["id"] not in answered)
                for intervention in [*approval_required, *oauth_required]:
                    await approvals_repo.update_status(
                        intervention.id, ToolApprovalStatus.EXPIRED, chat_user_id,
                    )

            # 把回执按 tool_use_id 配回请求。恢复后若已获得真实结果，先移除同一 ID 的中断占位回执。
            if tool_results:
                # Exactly one result per tool_call_id: a resumed call's real
                # result replaces any synthetic interrupted placeholder for the
                # same id instead of being appended alongside it.
                conversation_messages = strip_synthetic_interrupted_results(
                    conversation_messages,
                    {result["tool_use_id"] for result in tool_results},
                )
                # 消息外层使用 user 角色，内部内容仍是工具回执。追加到历史后，下次请求模型就能读到执行结果。
                tool_result_message: MessageParam = {"role": "user", "content": tool_results}
                conversation_messages.append(tool_result_message)
                for tool_result in tool_results:
                    yield sse_event("message", tool_result)
                yield sse_event("save_message", tool_result_message)
                for approval_id in completed_intervention_ids:
                    await approvals_repo.update_status(
                        approval_id, ToolApprovalStatus.COMPLETED, chat_user_id
                    )

            if finish_notice is not None:
                if closing_answer:
                    break
                continue

            blocked_for_intervention = [
                *approval_required,
                *oauth_required,
            ]
            queued_entries = await _queued_steering_messages(redis_client, chat_id)
            if blocked_for_intervention and not queued_entries:
                if await _close_without_steering(redis_client, chat_id):
                    queued_entries = []
                else:
                    queued_entries = await _queued_steering_messages(redis_client, chat_id)
            if queued_entries and blocked_for_intervention:
                answered_ids = {
                    result_id
                    for message in conversation_messages
                    for result_id in tool_result_ids(message)
                }
                blocked_ids = {
                    intervention.tool_call_id
                    for intervention in blocked_for_intervention
                    if intervention.tool_call_id is not None
                }
                superseded_results = [
                    synthetic_superseded_tool_result(tool_call)
                    for tool_call in tool_calls
                    if tool_call["id"] in blocked_ids
                    and tool_call["id"] not in answered_ids
                ]
                if superseded_results:
                    superseded_message: MessageParam = {
                        "role": "user", "content": superseded_results
                    }
                    conversation_messages.append(superseded_message)
                    for result in superseded_results:
                        yield sse_event("message", result)
                    yield sse_event("save_message", superseded_message)
                for intervention in blocked_for_intervention:
                    await approvals_repo.update_status(
                        intervention.id, ToolApprovalStatus.EXPIRED, chat_user_id
                    )
                async for steering_event in inject_steering(queued_entries):
                    yield steering_event
                continue

            if blocked_for_intervention:
                if oauth_required:
                    for oauth_intervention in oauth_required:
                        yield sse_event(
                            "oauth_required",
                            oauth_event_from_approval(oauth_intervention),
                        )
                    yield end_of_stream(
                        EndOfStreamReason.OAUTH_REQUIRED, message="OAuth required"
                    )
                else:
                    yield sse_event(
                        "approval_required",
                        approval_required_event(approval_required, tool_use_blocks),
                    )
                    yield end_of_stream(
                        EndOfStreamReason.APPROVAL_REQUIRED,
                        message="Approval required",
                    )
                return

            queued_entries = await _queued_steering_messages(redis_client, chat_id)
            if queued_entries:
                async for steering_event in inject_steering(queued_entries):
                    yield steering_event

        if finish_notice is not None and not await is_run_cancelled(redis_client, chat_id):
            text = finish_notice.message + "你可以补充信息或缩小请求范围后再试。"
            assistant_message = {"role": "assistant", "content": [{"type": "text", "text": text}]}
            conversation_messages.append(assistant_message)
            yield sse_event("message", {"type": "message_start", "message": {"role": "assistant", "content": []}})
            yield sse_event("message", {
                "type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""},
            })
            yield sse_event("message", {
                "type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text},
            })
            yield sse_event("message", {"type": "content_block_stop", "index": 0})
            yield sse_event("message", {"type": "message_stop"})
            yield sse_event("save_message", assistant_message)
            content_blocks_finalized = True

        # ----- Memory write (fire-and-forget) ----------------------------------
        if (
            memory_provider is not None
            and memory_write_key
            and effective_mode >= MemoryMode.CHAT
        ):
            try:
                last_user_content = None
                for msg in reversed(conversation_messages):
                    m = msg if isinstance(msg, dict) else dict(msg)
                    if m.get("role") == "user":
                        raw = m.get("content", "")
                        if isinstance(raw, list):
                            raw = " ".join(
                                b.get("text", "")
                                for b in raw
                                if isinstance(b, dict) and b.get("type") == "text"
                            )
                        if not raw:
                            continue
                        last_user_content = raw
                        break
                if last_user_content and assistant_message:
                    assistant_content = "".join(
                        b.get("text", "")
                        for b in assistant_message.get("content", [])
                        if isinstance(b, dict) and b.get("type") == "text"
                    )
                    if assistant_content:
                        turn: list[MessageParam] = [
                            {"role": "user", "content": last_user_content},
                            {"role": "assistant", "content": assistant_content},
                        ]
                        asyncio.create_task(
                            memory_provider.add(messages=turn, key=memory_write_key)
                        )
            except Exception as e:
                logger.warning(f"Memory write setup failed for chat {chat_id}: {e}")

        yield end_of_stream(EndOfStreamReason.COMPLETED, message="Stream ended")

    except asyncio.CancelledError:
        logger.info(f"Stream cancelled for chat {chat_id}")
        if not content_blocks_finalized:
            partial = partial_assistant_message(content_blocks)
            if partial is not None:
                conversation_messages.append(partial)
                yield f"event: save_message\ndata: {json.dumps(partial)}\n\n"
        raise
    except Exception as e:
        logger.error(f"Failed to generate AI response with tools: {e}", exc_info=True)
        partial = None
        if not content_blocks_finalized:
            partial = partial_assistant_message(content_blocks)
            if partial is not None:
                conversation_messages.append(partial)
        # Persist the failed turn even when the assistant row was already
        # finalized (e.g. an exception raised during tool preflight/execution
        # after the tool-call content was saved): ``persist_and_transform``
        # creates a dedicated error row for it under the current parent.
        yield save_error_sse(e, partial_message=partial)
        yield stream_error_sse(e)
