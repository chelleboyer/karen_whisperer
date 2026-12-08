"""Turn-level tracing: group transcripts and tool calls into turns, then log and trace each turn.

A turn starts with a customer utterance and collects every tool call and robot reply until the
next utterance or a quiet period. Each turn becomes one line in the local interaction log and,
when LANGSMITH_LIVE_LOGGING is on, one LangSmith trace with a child run per tool call.

Events arrive from the realtime loop and are handed to a worker thread, so classification, disk
writes and network calls never delay the conversation.
"""

import os
import json
import time
import queue
import logging
import threading
from uuid import uuid4
from typing import Any
from datetime import datetime, timezone
from dataclasses import field, dataclass
from collections.abc import Callable

from karen_whisperer.policy.policy_engine import decide_policy
from karen_whisperer.policy.tone_classifier import classify_tone
from karen_whisperer.policy.intent_classifier import classify_intent
from karen_whisperer.policy.interaction_logger import (
    InteractionRecord,
    log_interaction,
    attach_auto_scores,
)
from karen_whisperer.policy.response_generator import BANNED_PHRASES


logger = logging.getLogger(__name__)

IDLE_FLUSH_SECONDS = 8.0  # a turn with no new event for this long is considered finished
MAX_LOGGED_CHARS = 4000  # tool results can hold camera frames; keep traces readable
DEFAULT_LANGSMITH_PROJECT = "karen_whisperer"


@dataclass
class ToolCall:
    """One finished tool call. Times are ``time.time()`` seconds."""

    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]
    started_at: float
    ended_at: float

    @property
    def error(self) -> str | None:
        """Return the tool's error message, if it reported one."""
        error = self.result.get("error") if isinstance(self.result, dict) else None
        return str(error) if error else None

    @property
    def duration_ms(self) -> int:
        """Return how long the tool ran."""
        return int((self.ended_at - self.started_at) * 1000)


@dataclass
class Turn:
    """Everything that happened between one customer utterance and the next."""

    started_at: float
    user_text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    replies: list[str] = field(default_factory=list)
    first_reply_at: float | None = None
    ended_at: float | None = None
    turn_id: str = field(default_factory=lambda: str(uuid4()))

    @property
    def response_text(self) -> str:
        """Return everything the robot said in this turn."""
        return " ".join(self.replies)


TurnSink = Callable[[Turn], None]
_Event = tuple[str, float, tuple[Any, ...]]


class TurnTracer:
    """Assemble conversation events into turns on a worker thread and pass each to a sink."""

    def __init__(self, sink: TurnSink, idle_flush_seconds: float = IDLE_FLUSH_SECONDS) -> None:
        """Start the worker thread."""
        self._sink = sink
        self._idle_flush_seconds = idle_flush_seconds
        self._events: queue.Queue[_Event | None] = queue.Queue()
        self._turn: Turn | None = None
        self._worker = threading.Thread(target=self._run, name="turn-tracer", daemon=True)
        self._worker.start()

    def on_transcript(self, role: str, text: str) -> None:
        """Queue one completed utterance."""
        self._events.put(("transcript", time.time(), (role, text)))

    def on_tool_call(
        self, name: str, arguments: dict[str, Any], result: dict[str, Any], started_at: float, ended_at: float
    ) -> None:
        """Queue one finished tool call."""
        self._events.put(("tool", ended_at, (ToolCall(name, arguments, result, started_at, ended_at),)))

    def close(self, timeout: float = 10.0) -> None:
        """Flush the open turn and stop the worker."""
        self._events.put(None)
        self._worker.join(timeout)

    def _run(self) -> None:
        while True:
            try:
                event = self._events.get(timeout=self._idle_flush_seconds)
            except queue.Empty:
                self._finish_turn(time.time())
                continue
            if event is None:
                self._finish_turn(time.time())
                return
            kind, at, payload = event
            if kind == "tool":
                self._open_turn(at).tool_calls.append(payload[0])
                continue
            role, text = payload
            if role == "user":
                self._finish_turn(at)
                self._turn = Turn(started_at=at, user_text=text)
            else:
                turn = self._open_turn(at)
                turn.replies.append(text)
                if turn.first_reply_at is None:
                    turn.first_reply_at = at

    def _open_turn(self, at: float) -> Turn:
        """Return the current turn, starting a robot-initiated one (greeting, idle behavior) if needed."""
        if self._turn is None:
            self._turn = Turn(started_at=at)
        return self._turn

    def _finish_turn(self, at: float) -> None:
        turn, self._turn = self._turn, None
        if turn is None:
            return
        turn.ended_at = at
        try:
            self._sink(turn)
        except Exception as exc:
            logger.warning("Failed to record turn %s: %s", turn.turn_id, exc)


def _truncate(value: Any) -> Any:
    """Return ``value`` unchanged when small, or a shortened JSON string when large."""
    text = json.dumps(value, ensure_ascii=False, default=str)
    if len(text) <= MAX_LOGGED_CHARS:
        return value
    return {"truncated": text[:MAX_LOGGED_CHARS], "original_chars": len(text)}


def build_record(turn: Turn, context: dict[str, Any]) -> InteractionRecord:
    """Classify a turn with the policy pipeline and describe it as an interaction record."""
    record = InteractionRecord(
        interaction_id=turn.turn_id,
        timestamp=datetime.fromtimestamp(turn.started_at, timezone.utc).isoformat(),
        transcript=turn.user_text,
        response_text=turn.response_text,
        model_version=context.get("model_version"),
    )
    if turn.user_text:
        intent = classify_intent(turn.user_text)
        tone = classify_tone(turn.user_text)
        decision = decide_policy(
            intent=intent.intent,
            tone=tone.tone,
            intent_confidence=intent.confidence,
            tone_confidence=tone.confidence,
            compliance_sensitive=intent.intent == "compliance_sensitive",
        )
        record.intent = intent.intent
        record.tone = tone.tone
        record.policy = decision.policy
        record.escalated = decision.escalate
        record.escalation_target = decision.escalate_target
        record.meta.update(
            intent_confidence=intent.confidence,
            tone_confidence=tone.confidence,
            reason=decision.reason,
        )
        if turn.first_reply_at is not None:
            record.latency_ms = int((turn.first_reply_at - turn.started_at) * 1000)

    lowered = turn.response_text.lower()
    record.meta.update(
        banned_phrases_present=[phrase for phrase in BANNED_PHRASES if phrase in lowered],
        tool_calls=[
            {
                "name": call.name,
                "arguments": _truncate(call.arguments),
                "error": call.error,
                "duration_ms": call.duration_ms,
            }
            for call in turn.tool_calls
        ],
        **context,
    )
    return record


def live_logging_enabled() -> bool:
    """Return whether turns should also be sent to LangSmith."""
    return os.getenv("LANGSMITH_LIVE_LOGGING", "").strip().lower() in ("1", "true", "yes", "on")


class LangSmithTurnExporter:
    """Send each turn to LangSmith as one trace with a child run per tool call."""

    def __init__(self, client: Any = None, project: str | None = None) -> None:
        """Create the exporter. ``client`` is a ``langsmith.Client``; one is created on first use if omitted."""
        self._client = client
        self._project = project or os.getenv("LANGSMITH_PROJECT", DEFAULT_LANGSMITH_PROJECT)

    def _resolve_client(self) -> Any:
        if self._client is None:
            from langsmith import Client  # optional dependency, only needed when live logging is on

            api_key = (os.getenv("LANGSMITH_API_KEY") or os.getenv("LANGCHAIN_API_KEY") or "").strip()
            if not api_key:
                raise RuntimeError("LANGSMITH_LIVE_LOGGING is on but LANGSMITH_API_KEY is not set")
            self._client = Client(api_key=api_key)
        return self._client

    def export(self, turn: Turn, record: InteractionRecord) -> None:
        """Post the trace for one turn and attach its automatic scores."""
        from langsmith.run_trees import RunTree

        client = self._resolve_client()
        metadata = {key: value for key, value in record.meta.items() if key != "tool_calls"}
        root = RunTree(
            name="karen_whisperer_turn",
            run_type="chain",
            inputs={"transcript": turn.user_text},
            start_time=datetime.fromtimestamp(turn.started_at, timezone.utc),
            extra={"metadata": {**metadata, "latency_ms": record.latency_ms, "model_version": record.model_version}},
            session_name=self._project,
            ls_client=client,
        )
        for call in turn.tool_calls:
            child = root.create_child(
                name=f"tool_call:{call.name}",
                run_type="tool",
                inputs={"tool_name": call.name, "arguments": _truncate(call.arguments)},
                start_time=datetime.fromtimestamp(call.started_at, timezone.utc),
            )
            child.end(
                outputs=_truncate(call.result) if isinstance(call.result, dict) else {"result": str(call.result)},
                error=call.error,
                end_time=datetime.fromtimestamp(call.ended_at, timezone.utc),
            )
        root.end(
            outputs={
                "response_text": record.response_text,
                "intent": record.intent,
                "tone": record.tone,
                "policy": record.policy,
                "escalated": record.escalated,
                "escalation_target": record.escalation_target,
                "tools_called": [call.name for call in turn.tool_calls],
            },
            end_time=datetime.fromtimestamp(turn.ended_at or time.time(), timezone.utc),
        )
        root.post(exclude_child_runs=False)
        attach_auto_scores(client, root.id, record)


def build_turn_sink(
    describe_runtime: Callable[[], dict[str, Any]],
    exporter: LangSmithTurnExporter | None = None,
) -> TurnSink:
    """Return a sink that logs every turn locally and, when live logging is on, to LangSmith."""
    session_id = str(uuid4())
    exporter = exporter or LangSmithTurnExporter()

    def record_turn(turn: Turn) -> None:
        try:
            context = describe_runtime()
        except Exception as exc:
            logger.warning("Could not describe the runtime for turn %s: %s", turn.turn_id, exc)
            context = {}
        record = build_record(turn, {"session_id": session_id, **context})
        log_interaction(record)
        if live_logging_enabled():
            try:
                exporter.export(turn, record)
            except Exception as exc:
                logger.warning("LangSmith export failed for turn %s: %s", turn.turn_id, exc)

    return record_turn
