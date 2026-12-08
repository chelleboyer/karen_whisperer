"""Send two real test messages to Slack through the escalation tool, without the robot or daemon.

Usage:
    .venv\\Scripts\\python.exe scripts\\check_slack.py
"""

import os
import sys
import asyncio

from karen_whisperer.environment import configure


configure()

from karen_whisperer.tools.escalate_to_slack import SlackEscalationTool  # noqa: E402


async def run(tool: SlackEscalationTool) -> None:
    """Send one demand signal and one risk signal."""
    print("\n--- Test 1: demand signal ---")
    result = await tool(
        deps=None,  # not needed for the Slack-only path
        signal_type="demand",
        summary="TEST: Multiple customers asking for Red Bull — not currently stocked.",
        evidence=[
            "Customer 1 asked for Red Bull Sugar Free",
            "Customer 2 asked for 'energy drinks in the back'",
            "Customer 3 asked specifically for Red Bull 12-pack",
        ],
        recommendation="Consider stocking Red Bull Sugar Free (250ml) near the coolers.",
    )
    print("Result:", result)

    print("\n--- Test 2: risk signal ---")
    result = await tool(
        deps=None,
        signal_type="risk",
        summary="TEST: Customer expressed frustration about bathroom cleanliness.",
        evidence=[
            "Customer said 'this is disgusting' about the bathroom",
            "Sentiment flagged as angry",
            "Confidence in handling: 0.4",
        ],
    )
    print("Result:", result)


if __name__ == "__main__":
    if not os.getenv("SLACK_WEBHOOK_URL"):
        sys.exit("ERROR: SLACK_WEBHOOK_URL is not set in .env")
    asyncio.run(run(SlackEscalationTool()))
