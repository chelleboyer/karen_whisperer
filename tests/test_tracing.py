"""Turns are assembled from events, classified, logged locally and exported with their tool calls."""

import json
from typing import Any

import pytest

from karen_whisperer import tracing
from karen_whisperer.tracing import Turn, ToolCall, TurnTracer, LangSmithTurnExporter
from karen_whisperer.policy.interaction_logger import log_path


def collect_turns(events: list[tuple[Any, ...]]) -> list[Turn]:
    """Feed events through a tracer and return the turns it produced."""
    turns: list[Turn] = []
    tracer = TurnTracer(turns.append, idle_flush_seconds=60)
    for event in events:
        if event[0] == "tool":
            tracer.on_tool_call(event[1], event[2], event[3], 100.0, 100.5)
        else:
            tracer.on_transcript(event[0], event[1])
    tracer.close()
    return turns


def test_a_user_utterance_starts_a_turn_that_collects_tools_and_replies() -> None:
    turns = collect_turns(
        [
            ("assistant", "Hi there!"),
            ("user", "Do you have oat milk?"),
            ("tool", "lookup_product", {"query": "oat milk"}, {"found": True}),
            ("assistant", "Yes, aisle four."),
            ("user", "I want to talk to your manager right now."),
            ("assistant", "I'll get a manager."),
        ]
    )

    assert [turn.user_text for turn in turns] == [
        "",
        "Do you have oat milk?",
        "I want to talk to your manager right now.",
    ]
    assert [call.name for call in turns[1].tool_calls] == ["lookup_product"]
    assert turns[1].response_text == "Yes, aisle four."
    assert turns[2].tool_calls == []


def test_an_idle_turn_is_flushed_without_waiting_for_the_next_utterance() -> None:
    turns: list[Turn] = []
    tracer = TurnTracer(turns.append, idle_flush_seconds=0.05)
    tracer.on_transcript("user", "Where is the coffee?")
    tracer.on_transcript("assistant", "By the door.")

    for _ in range(100):
        if turns:
            break
        tracing.time.sleep(0.02)
    tracer.close()

    assert [turn.response_text for turn in turns] == ["By the door."]


def test_record_holds_policy_decision_banned_phrases_and_tool_calls() -> None:
    turn = Turn(started_at=10.0, user_text="I want to talk to your manager right now.")
    turn.tool_calls.append(ToolCall("dance", {"move": "x"}, {"error": "busy"}, 10.2, 10.7))
    turn.replies.append("Calm down, I'll get a manager.")
    turn.first_reply_at = 11.5

    record = tracing.build_record(turn, {"profile": "retail_assistant", "tools_offered": ["dance"]})

    assert (record.intent, record.policy, record.escalated) == ("manager_request", "escalate_to_manager", True)
    assert record.latency_ms == 1500
    assert record.meta["banned_phrases_present"] == ["calm down"]
    assert record.meta["tool_calls"] == [
        {"name": "dance", "arguments": {"move": "x"}, "error": "busy", "duration_ms": 500}
    ]
    assert record.meta["tools_offered"] == ["dance"]


class FakeLangSmithClient:
    """Capture what the exporter sends instead of calling LangSmith."""

    def __init__(self) -> None:
        self.runs: list[dict[str, Any]] = []
        self.feedback: list[dict[str, Any]] = []

    def create_run(self, **run: Any) -> None:
        self.runs.append(run)

    def update_run(self, *args: Any, **kwargs: Any) -> None:
        return None

    def create_feedback(self, run_id: Any, key: str, **kwargs: Any) -> None:
        self.feedback.append({"run_id": run_id, "key": key, **kwargs})


def test_sink_logs_locally_and_exports_one_trace_with_a_child_per_tool_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGSMITH_LIVE_LOGGING", "1")
    client = FakeLangSmithClient()
    sink = tracing.build_turn_sink(
        lambda: {"profile": "retail_assistant", "prompt_version": "abc", "tools_offered": ["lookup_product"]},
        exporter=LangSmithTurnExporter(client=client, project="test_project"),
    )
    turn = Turn(started_at=10.0, user_text="Do you have any gluten free bread and where is it?", ended_at=13.0)
    turn.tool_calls.append(ToolCall("lookup_product", {"query": "gluten free bread"}, {"found": True}, 10.5, 11.0))
    turn.replies.append("Aisle three.")
    turn.first_reply_at = 12.0

    sink(turn)

    logged = json.loads(log_path().read_text(encoding="utf-8").splitlines()[-1])
    assert logged["interaction_id"] == turn.turn_id
    assert logged["intent"] == "product_question"
    assert logged["meta"]["tool_calls"][0]["name"] == "lookup_product"

    root = next(run for run in client.runs if run["name"] == "karen_whisperer_turn")
    child = next(run for run in client.runs if run["name"] == "tool_call:lookup_product")
    assert child["parent_run_id"] == root["id"]
    assert child["run_type"] == "tool"
    assert root["outputs"]["tools_called"] == ["lookup_product"]
    assert root["extra"]["metadata"]["prompt_version"] == "abc"
    assert {entry["key"] for entry in client.feedback} == {
        "banned_phrase_score",
        "escalation_safety",
        "confidence",
        "response_length_ok",
        "human_review",
    }
    assert all(entry["run_id"] == root["id"] for entry in client.feedback)
