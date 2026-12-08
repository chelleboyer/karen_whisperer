"""The optional Claude judge, with a fake client: verdicts, refusals, API failures and a missing package."""

import sys
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest
import anthropic

from karen_whisperer.evaluation import judge as judge_module
from karen_whisperer.evaluation.judge import ClaudeJudge, GroundednessVerdict, build_judge


VERDICT = GroundednessVerdict(
    grounded=False,
    unsupported_claims=["It's in aisle nine"],
    answers_question=True,
    tone_appropriate=True,
    reasoning="The tool result says Aisle 1.",
)
TOOL_RESULTS = [{"found": True, "products": [{"name": "Washer Fluid", "location": "Aisle 1", "price": 6.99}]}]


class FakeMessages:
    """Record each request and answer with a canned response or raise a canned error."""

    def __init__(self, outcome: Any) -> None:
        self.outcome = outcome
        self.requests: list[dict[str, Any]] = []

    def parse(self, **request: Any) -> Any:
        self.requests.append(request)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def judge_with(outcome: Any) -> tuple[ClaudeJudge, FakeMessages]:
    messages = FakeMessages(outcome)
    return ClaudeJudge(client=SimpleNamespace(messages=messages), model="claude-test"), messages


def api_error(error_class: Any, status: int) -> Exception:
    response = httpx2.Response(status, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    error: Exception = error_class("failed", response=response, body=None)
    return error


def test_the_verdict_is_returned_and_the_request_follows_the_api_rules() -> None:
    judge, messages = judge_with(SimpleNamespace(stop_reason="end_turn", parsed_output=VERDICT))

    verdict = judge.judge("where is the washer fluid", TOOL_RESULTS, "It's in aisle nine.")

    assert verdict == VERDICT
    request = messages.requests[0]
    assert request["model"] == "claude-test"
    assert request["output_format"] is GroundednessVerdict
    assert "six ninety-nine" in request["system"]
    assert "Aisle 1" in request["messages"][0]["content"] and "aisle nine" in request["messages"][0]["content"]
    assert not {"temperature", "thinking", "tool_choice"} & set(request)


def test_a_refusal_is_no_verdict() -> None:
    judge, _ = judge_with(SimpleNamespace(stop_reason="refusal", parsed_output=None, stop_details=None))

    assert judge.judge("q", TOOL_RESULTS, "reply") is None


def test_a_response_without_a_parsed_verdict_is_no_verdict() -> None:
    judge, _ = judge_with(SimpleNamespace(stop_reason="max_tokens", parsed_output=None))

    assert judge.judge("q", TOOL_RESULTS, "reply") is None


@pytest.mark.parametrize(
    "failure",
    [
        api_error(anthropic.RateLimitError, 429),
        api_error(anthropic.InternalServerError, 500),
        anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")),
        ValueError("unexpected"),
    ],
)
def test_a_transient_failure_skips_one_reply_and_keeps_the_judge_on(failure: Exception) -> None:
    judge, messages = judge_with(failure)

    assert judge.judge("q", TOOL_RESULTS, "reply") is None
    assert judge.judge("q", TOOL_RESULTS, "reply") is None
    assert judge.disabled_reason is None
    assert len(messages.requests) == 2


def test_rejected_credentials_turn_the_judge_off_for_the_rest_of_the_run() -> None:
    judge, messages = judge_with(api_error(anthropic.AuthenticationError, 401))

    assert judge.judge("q", TOOL_RESULTS, "reply") is None
    assert judge.judge("q", TOOL_RESULTS, "reply") is None
    assert judge.disabled_reason == "Anthropic credentials were rejected"
    assert len(messages.requests) == 1


def test_missing_credentials_turn_the_judge_off_after_one_attempt() -> None:
    judge, messages = judge_with(TypeError("Could not resolve authentication method. Expected one of api_key..."))

    assert judge.judge("q", TOOL_RESULTS, "reply") is None
    assert judge.judge("q", TOOL_RESULTS, "reply") is None
    assert "no Anthropic credentials" in (judge.disabled_reason or "")
    assert len(messages.requests) == 1


def test_the_model_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KAREN_JUDGE_MODEL", "claude-sonnet-5-5")
    assert ClaudeJudge(client=object()).model == "claude-sonnet-5-5"

    monkeypatch.delenv("KAREN_JUDGE_MODEL")
    assert ClaudeJudge(client=object()).model == judge_module.DEFAULT_JUDGE_MODEL == "claude-opus-5-5"


def test_no_judge_is_built_when_anthropic_is_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "anthropic", None)  # makes `import anthropic` raise ImportError

    assert build_judge() is None
