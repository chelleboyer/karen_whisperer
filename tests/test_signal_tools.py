"""The signal tools: recording, aggregation over a time window, and failures reported as errors."""

import json
import asyncio
from typing import Any
from pathlib import Path
from datetime import datetime, timezone, timedelta

import httpx
import pytest
from tenacity import wait_none
from reachy_mini_conversation_app.tools import core_tools


@pytest.fixture(autouse=True)
def own_data_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Give every test an empty data directory."""
    monkeypatch.setenv("KAREN_WHISPERER_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    return tmp_path


def call(name: str, **arguments: Any) -> dict[str, Any]:
    """Run one tool the way the conversation app would, without a robot."""
    core_tools.initialize_tools(instance_path=None)
    result: dict[str, Any] = asyncio.run(core_tools.get_tools()[name](None, **arguments))
    return result


def record(entity: str, resolved: bool = True, sentiment: str = "neutral", confidence: float = 0.9) -> dict[str, Any]:
    """Record one signal."""
    return call(
        "record_interaction_signal",
        intent="product_search",
        entity=entity,
        resolved=resolved,
        confidence=confidence,
        sentiment=sentiment,
    )


def naive_utc_hours_ago(hours: float) -> str:
    """Return a timestamp in the format signals were stored in before timestamps carried a timezone."""
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).replace(tzinfo=None).isoformat()


def test_recorded_signals_are_aggregated_per_entity() -> None:
    assert record("oat milk", resolved=False, confidence=0.9)["signal_count"] == 1
    record("oat milk", sentiment="angry", confidence=0.6)
    last = record("oat milk", confidence=0.6)
    record("diesel")

    aggregates = call("check_signal_aggregates", entity="oat milk")

    assert last == {"success": True, "message": "Signal recorded", "signal_count": 3}
    assert aggregates["entity"] == "oat milk"
    assert aggregates["window_hours"] == 24.0
    assert aggregates["count"] == 3
    assert aggregates["unresolved_count"] == 1
    assert aggregates["unresolved_ratio"] == pytest.approx(1 / 3)
    assert aggregates["negative_sentiment_count"] == 1
    assert aggregates["negative_sentiment_ratio"] == pytest.approx(1 / 3)
    assert aggregates["average_confidence"] == 0.7
    assert aggregates["recent_signals"][0] == {
        "intent": "product_search",
        "resolved": False,
        "sentiment": "neutral",
        "confidence": 0.9,
    }


def test_only_the_five_most_recent_signals_are_listed() -> None:
    for _ in range(7):
        record("coffee")

    aggregates = call("check_signal_aggregates", entity="coffee")

    assert aggregates["count"] == 7
    assert len(aggregates["recent_signals"]) == 5


def test_an_unknown_entity_has_no_signals() -> None:
    record("coffee")

    aggregates = call("check_signal_aggregates", entity="kombucha", window_hours=12)

    assert aggregates == {
        "entity": "kombucha",
        "window_hours": 12,
        "count": 0,
        "message": "No signals found for 'kombucha' in the last 12 hours",
    }


def test_entity_matching_ignores_case() -> None:
    record("Oat Milk")

    assert call("check_signal_aggregates", entity="oat milk")["count"] == 1


def test_signals_older_than_the_window_are_excluded(own_data_dir: Path) -> None:
    old = {"intent": "product_search", "entity": "coffee", "resolved": True, "confidence": 0.9, "sentiment": "neutral"}
    stored = [{**old, "timestamp": naive_utc_hours_ago(48)}, {**old, "timestamp": naive_utc_hours_ago(2)}]
    (own_data_dir / "signals.json").write_text(json.dumps(stored), encoding="utf-8")

    assert call("check_signal_aggregates", entity="coffee", window_hours=24)["count"] == 1
    assert call("check_signal_aggregates", entity="coffee", window_hours=72)["count"] == 2


def test_a_signal_that_cannot_be_saved_is_reported_as_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    blocked = tmp_path / "not_a_directory"
    blocked.write_text("a file where the data directory should be", encoding="utf-8")
    monkeypatch.setenv("KAREN_WHISPERER_DATA_DIR", str(blocked))

    result = record("coffee")

    assert result["success"] is False
    assert result["error"]


def test_a_corrupt_signal_file_is_reported_and_left_untouched(own_data_dir: Path) -> None:
    (own_data_dir / "signals.json").write_text("{not json", encoding="utf-8")

    assert record("coffee")["error"].startswith("JSONDecodeError")
    assert call("check_signal_aggregates", entity="coffee")["error"].startswith("JSONDecodeError")
    assert (own_data_dir / "signals.json").read_text(encoding="utf-8") == "{not json"


def test_malformed_rows_are_skipped_and_naive_timestamps_still_count(own_data_dir: Path) -> None:
    good = {"intent": "product_search", "entity": "coffee", "resolved": False, "confidence": 0.8, "sentiment": "angry"}
    stored = [
        {**good, "timestamp": naive_utc_hours_ago(1)},
        {"timestamp": naive_utc_hours_ago(1), "intent": "no entity"},
        {**good, "timestamp": "yesterday-ish"},
        {"entity": "coffee", "timestamp": naive_utc_hours_ago(1)},
        "not even an object",
    ]
    (own_data_dir / "signals.json").write_text(json.dumps(stored), encoding="utf-8")

    aggregates = call("check_signal_aggregates", entity="coffee")

    assert aggregates["count"] == 2
    assert aggregates["unresolved_count"] == 2
    assert aggregates["negative_sentiment_count"] == 1
    assert aggregates["average_confidence"] == 0.4


@pytest.mark.parametrize("window_hours", [0, -3, "soon"])
def test_a_window_that_is_not_a_positive_number_is_an_error(window_hours: Any) -> None:
    assert "error" in call("check_signal_aggregates", entity="coffee", window_hours=window_hours)


def test_new_signals_are_stored_with_a_timezone(own_data_dir: Path) -> None:
    record("coffee")

    stored = json.loads((own_data_dir / "signals.json").read_text(encoding="utf-8"))
    assert datetime.fromisoformat(stored[0]["timestamp"]).tzinfo is not None
    assert [path.name for path in own_data_dir.iterdir()] == ["signals.json"]


def escalate(**overrides: Any) -> dict[str, Any]:
    """Escalate one demand signal."""
    arguments = {"signal_type": "demand", "summary": "Many requests for oat milk", "evidence": ["asked three times"]}
    return call("escalate_to_slack", **{**arguments, **overrides})


def slack_answers(monkeypatch: pytest.MonkeyPatch, status_code: int) -> list[httpx.Request]:
    """Point the tool at a fake Slack that answers every post with ``status_code``, without waiting between retries."""
    requests: list[httpx.Request] = []
    real_client = httpx.AsyncClient

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status_code, text="ok" if status_code == 200 else "no_service")

    core_tools.initialize_tools(instance_path=None)
    tool_class = type(core_tools.get_tools()["escalate_to_slack"])
    monkeypatch.setattr(tool_class._send_to_slack.retry, "wait", wait_none())
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(respond), **kwargs)
    )
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.test/services/T000/B000/XXXX")
    return requests


def test_escalation_without_evidence_is_refused_with_an_error() -> None:
    result = escalate(evidence=[])

    assert result["success"] is False
    assert result["error"] == "evidence_required"


def test_escalation_is_posted_to_slack_when_the_webhook_works(
    monkeypatch: pytest.MonkeyPatch, own_data_dir: Path
) -> None:
    requests = slack_answers(monkeypatch, 200)

    result = escalate(recommendation="Stock oat milk")

    assert result == {
        "success": True,
        "message": "Successfully notified team about demand signal",
        "signal_type": "demand",
    }
    assert len(requests) == 1
    blocks = json.loads(requests[0].content)["blocks"]
    assert [block["type"] for block in blocks] == ["header", "section", "section", "section", "context"]
    assert "asked three times" in blocks[2]["text"]["text"]
    assert not (own_data_dir / "escalations.json").exists()


def test_a_rejected_webhook_falls_back_to_the_local_file_without_retrying(
    monkeypatch: pytest.MonkeyPatch, own_data_dir: Path
) -> None:
    requests = slack_answers(monkeypatch, 404)

    result = escalate()

    assert len(requests) == 1
    assert (result["success"], result["fallback"]) == (True, "local_logging")
    assert result["status"] == "not_sent_webhook_error_HTTPStatusError"
    saved = json.loads((own_data_dir / "escalations.json").read_text(encoding="utf-8"))
    assert saved[0]["summary"] == "Many requests for oat milk"
    assert datetime.fromisoformat(saved[0]["timestamp"]).tzinfo is not None


def test_a_failing_slack_server_is_retried_before_falling_back(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = slack_answers(monkeypatch, 500)

    result = escalate()

    assert len(requests) == 3
    assert result["fallback"] == "local_logging"


def test_an_escalation_that_can_be_neither_sent_nor_saved_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    blocked = tmp_path / "not_a_directory"
    blocked.write_text("a file where the data directory should be", encoding="utf-8")
    monkeypatch.setenv("KAREN_WHISPERER_DATA_DIR", str(blocked))

    result = escalate()

    assert result["success"] is False
    assert result["error"]
    assert "fallback" not in result
