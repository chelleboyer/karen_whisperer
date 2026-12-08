"""The realtime text harness: the send, tool call, result, follow-up loop against a fake connection."""

import os
import json
import asyncio
from types import SimpleNamespace
from typing import Any
from pathlib import Path
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

import pytest

from karen_whisperer.paths import data_dir
from karen_whisperer.evaluation.harness import (
    TurnResult,
    ScriptedTools,
    LiveRetailTools,
    RealtimeSession,
    rate_limit_from,
    run_conversation,
    isolated_tool_environment,
)


SPEAKING_TOOLS = {"lookup_product", "record_interaction_signal"}  # the model speaks after these; not after "dance"


def event(kind: str, **fields: Any) -> SimpleNamespace:
    """Build one backend event."""
    return SimpleNamespace(type=kind, **fields)


def tool_call(name: str, arguments: str, call_id: str) -> SimpleNamespace:
    return event("response.function_call_arguments.done", name=name, arguments=arguments, call_id=call_id)


def spoken(text: str) -> list[SimpleNamespace]:
    return [event("response.output_audio.delta"), event("response.output_audio_transcript.done", transcript=text)]


def done(**response: Any) -> SimpleNamespace:
    return event("response.done", response=SimpleNamespace(metadata=None, status="completed", **response))


class FakeConnection:
    """Replay one scripted list of events per ``response.create`` and record everything the harness sends."""

    def __init__(self, responses: list[list[SimpleNamespace]]) -> None:
        self._responses = list(responses)
        self._events: asyncio.Queue[SimpleNamespace] = asyncio.Queue()
        self.sent: list[dict[str, Any]] = []
        self.deleted: list[str] = []
        self.confirm_deletions = True
        self.session = SimpleNamespace(update=self._update_session)
        self.conversation = SimpleNamespace(item=SimpleNamespace(create=self._create_item, delete=self._delete_item))
        self.response = SimpleNamespace(create=self._create_response)

    async def _update_session(self, session: dict[str, Any]) -> None:
        self.sent.append({"type": "session.update", "session": session})

    async def _create_item(self, item: dict[str, Any]) -> None:
        self.sent.append(item)
        # Like the backend, echo every created item back with the id it was given.
        echoed = SimpleNamespace(id=f"item_{len(self.sent)}")
        self._events.put_nowait(SimpleNamespace(type="conversation.item.created", item=echoed))

    async def _delete_item(self, item_id: str) -> None:
        self.deleted.append(item_id)
        if self.confirm_deletions:
            self._events.put_nowait(SimpleNamespace(type="conversation.item.deleted", item_id=item_id))

    async def recv(self) -> SimpleNamespace:
        return await self._events.get()

    async def _create_response(self) -> None:
        self.sent.append({"type": "response.create"})
        for scripted in self._responses.pop(0) if self._responses else []:
            self._events.put_nowait(scripted)

    def __aiter__(self) -> "FakeConnection":
        return self

    async def __anext__(self) -> SimpleNamespace:
        return await self._events.get()

    def sent_types(self) -> list[str]:
        return [item["type"] for item in self.sent]

    def tool_outputs(self) -> list[tuple[str, dict[str, Any]]]:
        return [
            (item["call_id"], json.loads(item["output"]))
            for item in self.sent
            if item["type"] == "function_call_output"
        ]


def run_turns(
    responses: list[list[SimpleNamespace]],
    tools: Any = None,
    lines: tuple[str, ...] = ("where is the coffee",),
    **options: Any,
) -> tuple[list[TurnResult], FakeConnection]:
    """Run ``lines`` through a session wired to a fake connection."""
    connection = FakeConnection(responses)

    @asynccontextmanager
    async def connect() -> AsyncIterator[FakeConnection]:
        yield connection

    session = RealtimeSession(
        tools or ScriptedTools(),
        session_config={"instructions": "the retail prompt"},
        connect=connect,
        needs_response=lambda name: name in SPEAKING_TOOLS,
        **options,
    )
    return asyncio.run(run_conversation(list(lines), session)), connection


def test_a_reply_without_tools_is_one_response() -> None:
    turns, connection = run_turns([[*spoken("Hello there."), done()]], lines=("hi",))

    assert (turns[0].reply, turns[0].tool_calls, turns[0].error) == ("Hello there.", [], None)
    assert turns[0].latency_ms is not None
    assert connection.sent[0] == {"type": "session.update", "session": {"instructions": "the retail prompt"}}
    assert connection.sent[1] == {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]}
    assert connection.sent_types() == ["session.update", "message", "response.create"]


def test_a_tool_call_is_answered_and_followed_by_the_spoken_reply() -> None:
    tools = ScriptedTools({"lookup_product": {"found": True, "products": [{"name": "Coffee", "location": "Aisle 2"}]}})
    responses = [
        [tool_call("lookup_product", '{"query": "coffee"}', "call_1"), done()],
        [*spoken("Coffee is in aisle two."), done()],
    ]

    turns, connection = run_turns(responses, tools)

    call = turns[0].tool_calls[0]
    assert (call.name, call.arguments, call.round) == ("lookup_product", {"query": "coffee"}, 1)
    assert call.result["products"][0]["location"] == "Aisle 2"
    assert turns[0].reply == "Coffee is in aisle two."
    assert connection.tool_outputs() == [("call_1", call.result)]
    assert connection.sent_types() == [
        "session.update",
        "message",
        "response.create",
        "function_call_output",
        "response.create",
    ]


def test_parallel_tool_calls_get_one_output_each_and_a_single_follow_up() -> None:
    responses = [
        [
            tool_call("dance", "{}", "call_1"),
            tool_call("record_interaction_signal", '{"entity": "x"}', "call_2"),
            done(),
        ],
        [*spoken("Done."), done()],
    ]

    turns, connection = run_turns(responses)

    assert [(call.name, call.round) for call in turns[0].tool_calls] == [
        ("dance", 1),
        ("record_interaction_signal", 1),
    ]
    assert [call_id for call_id, _ in connection.tool_outputs()] == ["call_1", "call_2"]
    assert connection.sent_types().count("response.create") == 2


def test_a_tool_the_model_does_not_speak_after_gets_no_follow_up() -> None:
    turns, connection = run_turns([[tool_call("dance", '{"move": "x"}', "call_1"), done()]], lines=("dance for me",))

    assert [call.name for call in turns[0].tool_calls] == ["dance"]
    assert (turns[0].reply, turns[0].error, turns[0].latency_ms) == ("", None, None)
    assert connection.sent_types().count("response.create") == 1


def test_a_failed_tool_always_gets_a_follow_up() -> None:
    responses = [[tool_call("dance", "{}", "call_1"), done()], [*spoken("Sorry, I can't dance right now."), done()]]

    turns, connection = run_turns(responses, ScriptedTools({"dance": {"error": "busy"}}))

    assert turns[0].reply == "Sorry, I can't dance right now."
    assert connection.sent_types().count("response.create") == 2


@pytest.mark.parametrize("arguments", ["{not json", '["a", "list"]', "", None])
def test_arguments_that_are_not_a_json_object_become_empty(arguments: Any) -> None:
    responses = [[tool_call("lookup_product", arguments, "call_1"), done()], [*spoken("Hm."), done()]]

    turns, _ = run_turns(responses)

    assert turns[0].tool_calls[0].arguments == {}


def test_a_backend_error_ends_the_turn_at_once() -> None:
    failure = event("error", error=SimpleNamespace(message="session expired", code="session_expired"))

    turns, _ = run_turns([[failure]], lines=("hi", "never sent"), timeout_s=30)

    assert len(turns) == 1
    assert turns[0].error == "backend error: session expired (session_expired)"


def test_a_model_that_never_stops_calling_tools_is_cut_off() -> None:
    endless = [[tool_call("lookup_product", "{}", f"call_{index}"), done()] for index in range(10)]

    turns, connection = run_turns(endless, max_rounds=2)

    assert len(turns[0].tool_calls) == 2
    assert "2 rounds" in (turns[0].error or "")
    assert connection.sent_types().count("response.create") == 3


def test_a_backend_that_goes_quiet_times_out_instead_of_hanging() -> None:
    turns, _ = run_turns([[]], timeout_s=0.05)

    assert "0.05 seconds" in (turns[0].error or "")


def test_reply_and_context_carry_across_the_turns_of_one_session() -> None:
    responses = [[*spoken("Aisle two."), done()], [*spoken("It is"), *spoken("six ninety-nine."), done()]]

    turns, connection = run_turns(responses, lines=("where is the coffee", "how much is it"))

    assert [turn.reply for turn in turns] == ["Aisle two.", "It is six ninety-nine."]
    assert connection.sent_types().count("session.update") == 1


def test_a_session_that_cannot_open_is_reported_as_a_harness_error() -> None:
    @asynccontextmanager
    async def connect() -> AsyncIterator[FakeConnection]:
        raise ConnectionError("allocator unreachable")
        yield  # pragma: no cover

    session = RealtimeSession(ScriptedTools(), session_config={}, connect=connect, needs_response=lambda name: True)

    turns = asyncio.run(run_conversation(["hi"], session))

    assert turns[0].error == "session failed: ConnectionError: allocator unreachable"


def test_scripted_tools_serve_lists_in_order_and_stub_the_rest() -> None:
    tools = ScriptedTools({"lookup_product": [{"found": False}, {"found": True}], "get_store_info": {"hours": "24/7"}})

    results = [asyncio.run(tools.run("lookup_product", {})) for _ in range(3)]

    assert results == [{"found": False}, {"found": True}, {"found": True}]
    assert asyncio.run(tools.run("get_store_info", {})) == {"hours": "24/7"}
    assert asyncio.run(tools.run("anything_else", {})) == {"status": "ok"}


def test_isolation_swaps_the_data_directory_removes_slack_and_restores_both(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.test/real")
    before = data_dir()

    with pytest.raises(RuntimeError), isolated_tool_environment() as eval_dir:
        assert data_dir() == eval_dir != before
        assert "SLACK_WEBHOOK_URL" not in os.environ
        raise RuntimeError("interrupted mid-run")

    assert data_dir() == before
    assert os.environ["SLACK_WEBHOOK_URL"] == "https://hooks.slack.test/real"
    assert not eval_dir.exists()


def test_live_retail_tools_write_only_to_the_isolated_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.test/real")
    signal = {
        "intent": "product_search",
        "entity": "oat milk",
        "resolved": False,
        "confidence": 0.8,
        "sentiment": "neutral",
    }
    escalation = {"signal_type": "demand", "summary": "Oat milk", "evidence": ["26 requests"]}

    with isolated_tool_environment() as eval_dir:
        tools = LiveRetailTools(eval_dir)
        recorded = asyncio.run(tools.run("record_interaction_signal", signal))
        aggregates = asyncio.run(tools.run("check_signal_aggregates", {"entity": "oat milk"}))
        escalated = asyncio.run(tools.run("escalate_to_slack", escalation))
        files = sorted(path.name for path in eval_dir.iterdir())

    assert recorded == {"success": True, "message": "Signal recorded", "signal_count": 1}
    assert aggregates["count"] == 1
    assert escalated["fallback"] == "local_logging"
    assert files == ["escalations.json", "signals.json"]


def test_live_retail_tools_refuse_to_run_outside_isolation(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.test/real")
    escalation = {"signal_type": "demand", "summary": "Oat milk", "evidence": ["26 requests"]}

    result = asyncio.run(LiveRetailTools(tmp_path).run("escalate_to_slack", escalation))

    assert "isolated_tool_environment" in result["error"]


def test_live_retail_tools_never_execute_robot_or_unknown_tools(tmp_path: Path) -> None:
    with isolated_tool_environment() as eval_dir:
        tools = LiveRetailTools(eval_dir, scripted={"lookup_product": {"found": False, "products": []}})
        results = {
            name: asyncio.run(tools.run(name, {}))
            for name in ("dance", "camera", "move_head", "play_emotion", "task_cancel", "remote_mcp_tool")
        }
        scripted = asyncio.run(tools.run("lookup_product", {"query": "oat milk"}))
        bad_arguments = asyncio.run(tools.run("record_interaction_signal", {"unexpected": True}))

    assert set(map(json.dumps, results.values())) == {'{"status": "ok"}'}
    assert scripted == {"found": False, "products": []}
    assert bad_arguments["error"].startswith("TypeError")
    with pytest.raises(ValueError, match="dance"):
        LiveRetailTools(tmp_path, live=["dance"])


def test_a_429_from_the_session_allocator_is_recognised_with_its_cooldown() -> None:
    def refused(body: dict[str, Any], headers: dict[str, str]) -> Exception:
        response = SimpleNamespace(status_code=429, headers=headers, json=lambda: body)
        return RuntimeError("429 Too Many Requests", response)  # stands in for httpx.HTTPStatusError

    cooldown = refused(
        {"detail": {"code": "requester_rate_limited", "reason": "behavior_cooldown", "retry_after_s": 852}}, {}
    )
    cooldown.response = cooldown.args[1]  # type: ignore[attr-defined]
    header_only = refused({"detail": "slow down"}, {"retry-after": "30"})
    header_only.response = header_only.args[1]  # type: ignore[attr-defined]

    limited = rate_limit_from(cooldown)

    assert limited is not None and (limited.retry_after_s, limited.reason) == (852.0, "behavior_cooldown")
    assert "852 s" in str(limited)
    assert rate_limit_from(header_only).retry_after_s == 30.0  # type: ignore[union-attr]
    assert rate_limit_from(ConnectionError("down")) is None


def wipe(
    responses: list[list[SimpleNamespace]], confirm: bool = True
) -> tuple[bool, FakeConnection, list[TurnResult]]:
    """Run one line through a session, wipe it, and send a second line."""
    connection = FakeConnection(responses)
    connection.confirm_deletions = confirm

    @asynccontextmanager
    async def connect() -> AsyncIterator[FakeConnection]:
        yield connection

    async def scenario() -> tuple[bool, list[TurnResult]]:
        session = RealtimeSession(
            ScriptedTools(), session_config={}, connect=connect, needs_response=lambda name: name in SPEAKING_TOOLS
        )
        async with session:
            first = await session.send("where is the coffee")
            wiped = await session.reset(quiet_s=0.01, confirm_s=0.05)
            session.tools = ScriptedTools({"lookup_product": {"found": False}})
            second = await session.send("do you have oat milk")
            return wiped, [first, second]

    wiped, turns = asyncio.run(scenario())
    return wiped, connection, turns


def test_a_wipe_deletes_every_item_of_the_case_and_the_session_keeps_working() -> None:
    model_item = event("response.output_item.done", item=SimpleNamespace(id="model_message"))
    responses = [
        [tool_call("dance", "{}", "call_1"), done()],  # no follow-up: the tool result is echoed after the turn ends
        [tool_call("lookup_product", "{}", "call_2"), done()],
        [model_item, *spoken("No oat milk."), done()],
    ]

    wiped, connection, turns = wipe(responses)

    assert wiped is True
    assert connection.deleted and set(connection.deleted) == {"item_2", "item_4"}  # the user line and the tool result
    assert [turn.error for turn in turns] == [None, None]
    assert turns[1].tool_calls[0].result == {"found": False}
    assert turns[1].reply == "No oat milk."


def test_a_wipe_the_backend_does_not_confirm_is_reported_so_the_session_can_be_replaced() -> None:
    wiped, connection, _ = wipe([[*spoken("By the door."), done()], [*spoken("No."), done()]], confirm=False)

    assert wiped is False
    assert connection.deleted == ["item_2"]


def test_a_closed_session_cannot_be_wiped() -> None:
    session = RealtimeSession(
        ScriptedTools(), session_config={}, connect=lambda: None, needs_response=lambda name: True
    )  # type: ignore[arg-type, return-value]

    assert asyncio.run(session.reset()) is False
