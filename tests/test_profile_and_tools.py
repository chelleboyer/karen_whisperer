"""The retail profile and its tools load through the conversation app's own loader."""

import json
import asyncio

import pytest
from reachy_mini_conversation_app.tools import core_tools
from reachy_mini_conversation_app.prompts import get_session_instructions
from reachy_mini_conversation_app.profile_store import read_profile

from karen_whisperer.paths import data_dir


RETAIL_TOOLS = {
    "lookup_product",
    "get_active_promos",
    "get_store_info",
    "record_interaction_signal",
    "check_signal_aggregates",
    "escalate_to_slack",
}


def test_profile_lists_retail_and_movement_tools() -> None:
    tools = set(read_profile("retail_assistant").default_tools)

    assert RETAIL_TOOLS <= tools
    assert {"camera", "dance", "move_head", "play_emotion"} <= tools


def test_every_tool_in_the_profile_registers() -> None:
    core_tools.initialize_tools(instance_path=None)
    registered = core_tools.get_tools()

    missing = [name for name in read_profile("retail_assistant").default_tools if name not in registered]
    assert missing == []


def test_session_prompt_is_the_retail_prompt() -> None:
    assert get_session_instructions().startswith("You are Reachy, a frontline embodied agent")


def test_signal_tools_round_trip_through_the_data_directory() -> None:
    core_tools.initialize_tools(instance_path=None)
    tools = core_tools.get_tools()

    recorded = asyncio.run(
        tools["record_interaction_signal"](
            None, intent="product_request", entity="oat milk", resolved=False, confidence=0.9, sentiment="neutral"
        )
    )
    aggregates = asyncio.run(tools["check_signal_aggregates"](None, entity="oat milk"))

    assert recorded["success"] is True
    assert (data_dir() / "signals.json").is_file()
    assert json.dumps(aggregates).count("oat milk") >= 1


def test_escalation_is_saved_locally_when_slack_is_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    core_tools.initialize_tools(instance_path=None)

    result = asyncio.run(
        core_tools.get_tools()["escalate_to_slack"](
            None, signal_type="demand", summary="Many requests for oat milk", evidence=["asked three times"]
        )
    )

    assert result["fallback"] == "local_logging"
    saved = json.loads((data_dir() / "escalations.json").read_text(encoding="utf-8"))
    assert saved[-1]["summary"] == "Many requests for oat milk"
