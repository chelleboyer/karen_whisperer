"""Guard the two private upstream functions we wrap. A failure here after an upgrade means they moved."""

import asyncio
import inspect
from typing import Any

from reachy_mini_conversation_app.tools import core_tools
from reachy_mini_conversation_app.conversation_handler import ConversationHandler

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
