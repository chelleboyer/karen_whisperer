"""Slack escalation tool: tells the store team about a pattern the model judged worth human attention.

Without a webhook, or when Slack cannot be reached, the escalation is saved to the local data directory.
"""

import os
import logging
from typing import Any

import httpx
from tenacity import retry, wait_exponential, retry_if_exception, stop_after_attempt
from reachy_mini_conversation_app.tools.core_tools import Tool, ToolDependencies

from karen_whisperer.signals import utc_now, append_escalation


logger = logging.getLogger(__name__)

SIGNAL_EMOJI = {"demand": "📦", "confusion": "❓", "risk": "⚠️", "memory": "🧠"}


def _is_retryable(exc: BaseException) -> bool:
    """Return whether a failed Slack request is worth repeating: server errors and timeouts only."""
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    return isinstance(exc, httpx.TimeoutException)


class SlackEscalationTool(Tool):
    """Escalate a high-value signal to the organization via Slack. The model decides when; it should be rare."""

    name = "escalate_to_slack"
    description = (
        "Notify the organization of a high-value signal that warrants human attention. "
        "Use this when you detect patterns like: repeated product requests you can't fulfill, "
        "confusion about the same topic multiple times, or risk situations (frustration, safety concerns). "
        "Always provide clear evidence and a recommendation."
    )

    parameters_schema = {
        "type": "object",
        "properties": {
            "signal_type": {
                "type": "string",
                "enum": ["demand", "confusion", "risk", "memory"],
                "description": (
                    "Type of signal: "
                    "demand = many requests for unavailable items, "
                    "confusion = repeated questions despite answers, "
                    "risk = frustration/safety/uncertainty spike, "
                    "memory = long-term insight worth preserving"
                ),
            },
            "summary": {
                "type": "string",
                "description": "Concise summary of the situation (1-2 sentences)",
            },
            "evidence": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of specific observations that led to this escalation",
            },
            "recommendation": {
                "type": "string",
                "description": "Optional: Suggested next action for the team",
            },
        },
        "required": ["signal_type", "summary", "evidence"],
    }

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        reraise=True,
        retry=retry_if_exception(_is_retryable),
    )
    async def _send_to_slack(self, webhook_url: str, payload: dict[str, Any]) -> None:
        """Post ``payload`` to Slack. Retries on 5xx and timeouts; a 4xx (disabled webhook) raises at once."""
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(webhook_url, json=payload, headers={"Content-Type": "application/json"})
            if 400 <= response.status_code < 500:
                logger.warning(
                    "Slack webhook rejected with %s (client error — webhook may be disabled or URL invalid): %s",
                    response.status_code,
                    response.text[:200],
                )
            response.raise_for_status()

    def _format_slack_message(
        self, signal_type: str, summary: str, evidence: list[str], recommendation: str | None = None
    ) -> dict[str, Any]:
        """Build the Slack block message for one escalation."""
        emoji = SIGNAL_EMOJI.get(signal_type, "🤖")
        blocks: list[dict[str, Any]] = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"{emoji} Reachy Escalation: {signal_type.title()}"},
            },
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*Summary:*\n{summary}"}},
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": "*Evidence:*\n" + "\n".join(f"• {item}" for item in evidence)},
            },
        ]
        if recommendation:
            blocks.append(
                {"type": "section", "text": {"type": "mrkdwn", "text": f"*Recommendation:*\n{recommendation}"}}
            )
        blocks.append(
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": "Escalated by Reachy Mini Retail Assistant"}],
            }
        )
        return {"blocks": blocks}

    def _log_escalation_locally(
        self,
        signal_type: str,
        summary: str,
        evidence: list[str],
        recommendation: str | None = None,
        status: str = "not_sent_slack_unavailable",
    ) -> dict[str, Any]:
        """Save the escalation to the local escalation file. A local save counts as success, not failure."""
        try:
            path = append_escalation(
                {
                    "timestamp": utc_now().isoformat(),
                    "signal_type": signal_type,
                    "summary": summary,
                    "evidence": evidence,
                    "recommendation": recommendation,
                    "status": status,
                }
            )
        except Exception as exc:
            logger.error("Escalation could not be sent or saved (%s): %s — %s", exc, signal_type, summary)
            return {
                "success": False,
                "message": "Escalation was neither sent to Slack nor saved locally",
                "signal_type": signal_type,
                "status": status,
                "error": f"{type(exc).__name__}: {exc}",
            }
        logger.info("Escalation saved locally: %s — %s", signal_type, summary)
        return {
            "success": True,
            "message": f"Escalation saved locally (Slack unavailable). Check {path}",
            "signal_type": signal_type,
            "fallback": "local_logging",
            "status": status,
        }

    async def __call__(
        self,
        deps: ToolDependencies,
        signal_type: str,
        summary: str,
        evidence: list[str],
        recommendation: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Send the escalation to Slack, falling back to the local file. Returns an error if neither worked."""
        logger.info("Escalating %s signal to Slack: %s", signal_type, summary)

        if isinstance(evidence, str):
            evidence = [evidence]
        if not evidence:
            return {"success": False, "message": "Evidence is required for escalation", "error": "evidence_required"}
        evidence = [str(item) for item in evidence]

        webhook_url = os.getenv("SLACK_WEBHOOK_URL")
        if not webhook_url:
            logger.warning("SLACK_WEBHOOK_URL not set — logging escalation locally")
            return self._log_escalation_locally(signal_type, summary, evidence, recommendation)

        try:
            payload = self._format_slack_message(signal_type, summary, evidence, recommendation)
            await self._send_to_slack(webhook_url, payload)
        except httpx.HTTPError as exc:
            logger.error("Slack webhook failed (%s) — falling back to local escalation log", exc)
            return self._log_escalation_locally(
                signal_type, summary, evidence, recommendation, status=f"not_sent_webhook_error_{type(exc).__name__}"
            )
        except Exception as exc:
            logger.error("Unexpected error during Slack escalation (%s) — falling back to local log", exc)
            return self._log_escalation_locally(
                signal_type, summary, evidence, recommendation, status=f"not_sent_unexpected_{type(exc).__name__}"
            )

        logger.info("Successfully escalated %s signal to Slack", signal_type)
        return {
            "success": True,
            "message": f"Successfully notified team about {signal_type} signal",
            "signal_type": signal_type,
        }
