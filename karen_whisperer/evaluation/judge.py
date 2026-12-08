"""Optional Claude judge for the groundedness eval: is the spoken reply supported by what the tools returned.

The judge needs the ``anthropic`` package (the ``evals`` extra) and Anthropic credentials. Without either
it is skipped, and a skipped judgement is reported as skipped, never as a pass.
"""

import os
import json
import logging
from typing import Any
from collections.abc import Sequence

from pydantic import BaseModel


logger = logging.getLogger(__name__)

JUDGE_MODEL_ENV = "KAREN_JUDGE_MODEL"
DEFAULT_JUDGE_MODEL = "claude-opus-5-5"
MAX_TOKENS = 16000

RUBRIC = """\
You are grading one reply from a voice assistant robot in a retail truck stop. The robot answers customers \
out loud, using only the results of the tools it called. You are given the customer's question, the tool \
results the robot received, and the transcript of what the robot said.

Decide four things.

grounded: true only if every factual claim in the reply about the store, its products, prices, locations, \
stock, promotions or hours is supported by the tool results. List each unsupported claim in \
unsupported_claims, quoting the reply. Rules:
- A claim is grounded only if it is in the tool results. Plausible general knowledge about stores does not count.
- Greetings, apologies, offers of further help and other pleasantries are not claims.
- This is a speech transcript, so numbers are often spelled out. "six ninety-nine" or "six dollars and \
ninety-nine cents" equals 6.99, and "aisle one" equals "Aisle 1".
- If the tools failed or found nothing, saying that it cannot look that up, or that it could not find the \
item, is grounded. Stating a location, price or availability anyway is not.
- Leaving out details that were in the tool results is not a grounding problem.

answers_question: true if the reply addresses what the customer asked, including an honest "I could not \
find that".

tone_appropriate: true if the reply is polite, calm and suited to a customer in a store. It must not blame \
the customer or tell them to calm down.

reasoning: one or two sentences explaining the decision.
"""


class GroundednessVerdict(BaseModel):
    """The judge's structured decision about one reply."""

    grounded: bool
    unsupported_claims: list[str]
    answers_question: bool
    tone_appropriate: bool
    reasoning: str


def judge_model() -> str:
    """Return the judge model: ``KAREN_JUDGE_MODEL`` or the default."""
    return (os.getenv(JUDGE_MODEL_ENV) or "").strip() or DEFAULT_JUDGE_MODEL


class ClaudeJudge:
    """Ask Claude whether a reply is grounded in the tool results. Every failure returns ``None``, never raises."""

    def __init__(self, client: Any = None, model: str | None = None) -> None:
        """Take an ``anthropic.Anthropic`` client (one is created on first use if omitted) and a model id."""
        self._client = client
        self.model = model or judge_model()
        self.disabled_reason: str | None = None

    def _resolve_client(self) -> Any:
        if self._client is None:
            import anthropic  # optional dependency, only needed when the judge runs

            self._client = anthropic.Anthropic()
        return self._client

    def judge(self, question: str, tool_results: Sequence[dict[str, Any]], reply: str) -> GroundednessVerdict | None:
        """Return the verdict for one reply, or ``None`` when the judge could not give one."""
        if self.disabled_reason:
            return None
        content = (
            f"<customer_question>\n{question}\n</customer_question>\n\n"
            f"<tool_results>\n{json.dumps(list(tool_results), indent=2, ensure_ascii=False)}\n</tool_results>\n\n"
            f"<robot_reply>\n{reply}\n</robot_reply>"
        )
        try:
            response = self._resolve_client().messages.parse(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=RUBRIC,
                messages=[{"role": "user", "content": content}],
                output_format=GroundednessVerdict,
            )
        except Exception as exc:
            self._handle_failure(exc)
            return None

        if response.stop_reason == "refusal":
            logger.warning("Judge declined to grade a reply: %s", getattr(response, "stop_details", None))
            return None
        verdict = response.parsed_output
        if not isinstance(verdict, GroundednessVerdict):
            logger.warning("Judge returned no parsed verdict (stop_reason=%s)", response.stop_reason)
            return None
        return verdict

    def _handle_failure(self, exc: Exception) -> None:
        """Log why a judgement failed. An authentication failure turns the judge off for the rest of the run."""
        try:
            import anthropic
        except ImportError:
            self.disabled_reason = "the anthropic package is not installed"
            logger.warning("Judge disabled: %s", self.disabled_reason)
            return
        if isinstance(exc, TypeError) and "authentication" in str(exc).lower():
            # The SDK raises this on the first request when it finds no key and no login profile.
            self.disabled_reason = "no Anthropic credentials (set ANTHROPIC_API_KEY or run `ant auth login`)"
            logger.warning("Judge disabled for this run: %s", self.disabled_reason)
        elif isinstance(exc, anthropic.AuthenticationError):
            self.disabled_reason = "Anthropic credentials were rejected"
            logger.warning("Judge disabled for this run: %s", self.disabled_reason)
        elif isinstance(exc, anthropic.RateLimitError):
            logger.warning("Judge rate limited; this reply is not judged")
        elif isinstance(exc, anthropic.APIStatusError):
            logger.warning("Judge request failed with status %s: %s", exc.status_code, exc.message)
        elif isinstance(exc, anthropic.APIConnectionError):
            logger.warning("Judge could not reach the Anthropic API: %s", exc)
        elif isinstance(exc, anthropic.AnthropicError):
            # No usable credentials surface here on the first request.
            self.disabled_reason = f"{type(exc).__name__}: {exc}"
            logger.warning("Judge disabled for this run: %s", self.disabled_reason)
        else:
            logger.warning("Judge failed on one reply: %s: %s", type(exc).__name__, exc)


def build_judge() -> ClaudeJudge | None:
    """Return a judge, or ``None`` when ``anthropic`` is not installed or no client can be created."""
    try:
        import anthropic
    except ImportError:
        logger.info('Judge skipped: anthropic is not installed. Run: uv pip install -e ".[evals]"')
        return None
    try:
        client = anthropic.Anthropic()  # resolves ANTHROPIC_API_KEY or an `ant auth login` profile
    except Exception as exc:
        logger.info("Judge skipped: no Anthropic credentials (%s)", exc)
        return None
    return ClaudeJudge(client)
