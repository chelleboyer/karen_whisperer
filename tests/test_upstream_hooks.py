"""Guard the private upstream functions we wrap or borrow. A failure here after an upgrade means they moved."""

import asyncio
import inspect
from typing import Any
from pathlib import Path

import pytest
from reachy_mini_conversation_app import huggingface_realtime
from reachy_mini_conversation_app.tools import core_tools
from reachy_mini_conversation_app.conversation_handler import ConversationHandler
from reachy_mini_conversation_app.huggingface_realtime import HuggingFaceRealtimeHandler

from karen_whisperer import upstream_hooks


class RecordingObserver:
    """Collect every event the hooks deliver."""

    def __init__(self) -> None:
        self.transcripts: list[tuple[str, str]] = []
        self.tool_calls: list[tuple[str, dict[str, Any], dict[str, Any]]] = []

    def on_transcript(self, role: str, text: str) -> None:
        self.transcripts.append((role, text))

    def on_tool_call(
        self, name: str, arguments: dict[str, Any], result: dict[str, Any], started_at: float, ended_at: float
    ) -> None:
        assert ended_at >= started_at
        self.tool_calls.append((name, arguments, result))


EMIT_PARAMETERS = list(inspect.signature(ConversationHandler._emit_transcript).parameters)
DISPATCH_PARAMETERS = list(inspect.signature(core_tools._dispatch_tool_call).parameters)

observer = RecordingObserver()
upstream_hooks.install(observer)


def test_upstream_signatures_are_the_ones_we_wrap() -> None:
    assert EMIT_PARAMETERS == ["self", "role", "text", "final"]
    assert DISPATCH_PARAMETERS == ["tool_name", "args", "deps"]


def test_final_transcripts_reach_the_observer_and_upstream_observer_still_runs() -> None:
    seen_by_upstream: list[tuple[str, str, bool]] = []

    class Handler:
        _transcript_observer = staticmethod(lambda role, text, final: seen_by_upstream.append((role, text, final)))

    observer.transcripts.clear()
    ConversationHandler._emit_transcript(Handler(), "user", "where is the coffee", True)
    ConversationHandler._emit_transcript(Handler(), "user", "where is", False)

    assert observer.transcripts == [("user", "where is the coffee")]
    assert seen_by_upstream == [("user", "where is the coffee", True), ("user", "where is", False)]


def test_every_dispatched_tool_call_reaches_the_observer() -> None:
    observer.tool_calls.clear()
    result = asyncio.run(
        core_tools.dispatch_tool_call_with_manager("no_such_tool", '{"query": "coffee"}', None, object())
    )

    assert result == {"error": "unknown tool: no_such_tool"}
    assert observer.tool_calls == [("no_such_tool", {"query": "coffee"}, result)]


def test_describe_runtime_reports_profile_prompt_and_tools() -> None:
    runtime = upstream_hooks.describe_runtime()

    assert runtime["profile"] == "retail_assistant"
    assert len(runtime["prompt_version"]) == 12
    assert "lookup_product" in runtime["tools_offered"]
    assert "dance" in runtime["tools_offered"]


def test_upstream_session_methods_are_the_ones_the_eval_harness_borrows() -> None:
    def parameters(function: Any) -> list[str]:
        return list(inspect.signature(function).parameters)

    assert parameters(HuggingFaceRealtimeHandler._build_realtime_client) == ["self"]
    assert parameters(HuggingFaceRealtimeHandler._get_session_config) == ["self", "tool_specs"]
    assert parameters(HuggingFaceRealtimeHandler.get_current_voice) == ["self"]
    assert parameters(HuggingFaceRealtimeHandler._resolve_backend_voice) == ["self", "voice", "source", "fallback"]
    assert parameters(huggingface_realtime._parse_turn_latency) == ["metadata"]


def test_session_config_is_the_one_the_robot_sends(tmp_path: Path) -> None:
    session = upstream_hooks.realtime_session_config(tmp_path)

    assert session["type"] == "realtime"
    assert "You are Reachy, a frontline embodied agent" in session["instructions"]
    assert "lookup_product" in [tool["name"] for tool in session["tools"]]
    assert session["tool_choice"] == "auto"
    assert session["audio"]["output"]["voice"]
    assert session["audio"]["input"]["turn_detection"]["type"] == "server_vad"


def test_session_config_offers_only_the_tool_specs_it_is_given(tmp_path: Path) -> None:
    spec = {"type": "function", "name": "only_tool", "description": "x", "parameters": {"type": "object"}}

    session = upstream_hooks.realtime_session_config(tmp_path, [spec])

    assert [tool["name"] for tool in session["tools"]] == ["only_tool"]


def test_the_stand_in_reports_no_daemon_so_no_hardware_id_is_sent() -> None:
    stand_in = upstream_hooks._SessionStandIn()

    with pytest.raises(ConnectionError):
        stand_in.deps.reachy_mini.client.get_status(wait=False)
    assert stand_in.get_current_voice()


def test_unknown_tools_and_speaking_tools_need_a_response() -> None:
    core_tools.initialize_tools(instance_path=None)

    assert upstream_hooks.tool_needs_response("no_such_tool") is True
    assert upstream_hooks.tool_needs_response("lookup_product") is True
    assert upstream_hooks.tool_needs_response("dance") is False


def test_turn_latency_is_read_from_response_metadata() -> None:
    metadata = {"speech_to_speech.turn_latency": '{"llm_s": 0.878, "status": "completed"}'}

    latency = upstream_hooks.turn_latency(metadata)

    assert latency is not None
    assert (latency["llm_ms"], latency["status"]) == (878, "completed")
    assert upstream_hooks.turn_latency(None) is None
