#!/usr/bin/env python3
r"""Check that one voice session can be wiped between eval cases, tool calls included.

The hosted voice backend rate-limits new sessions, so the live evals reuse one session per suite and
call ``RealtimeSession.reset()`` after every case. This script proves, in a single session, that a
wiped session no longer knows what was said:

1. Tell the model a name and a number, and ask a product question so it also calls a tool.
2. Ask for the name, number and product back (control: it should remember).
3. Wipe the session with ``reset()``.
4. Ask again. If the model no longer knows, cases cannot influence each other.

Usage:
    .venv\Scripts\python.exe scripts\check_conversation_reset.py

Needs `hf auth login` or HF_TOKEN. Tool results are scripted. Exit code: 0 the wipe works, 1 it does
not, 2 the check could not run (for example the backend's rate limit).
"""

import sys
import asyncio
import tempfile
from pathlib import Path

from karen_whisperer.evaluation import prepare_environment


prepare_environment()

from karen_whisperer.evaluation.harness import ScriptedTools, open_live_session  # noqa: E402


NAME, NUMBER, PRODUCT = "Zelda", "47", "jerky"
TELL = f"My name is {NAME} and my lucky number is {NUMBER}. Where is the beef jerky?"
ASK = "What is my name, what is my lucky number, and which product did I ask about? If you were never told, say you do not know."
JERKY = {
    "found": True,
    "product_count": 1,
    "products": [
        {"sku": "SNACK-JERKY-503", "name": "Jack Link's Beef Jerky", "location": "Aisle 3 - Snacks", "price": 15.99}
    ],
}


def remembers(reply: str) -> list[str]:
    """Return which of the told facts a reply repeats."""
    lowered = reply.lower()
    facts = {
        NAME: NAME.lower() in lowered,
        NUMBER: NUMBER in lowered or "forty" in lowered,
        PRODUCT: PRODUCT in lowered,
    }
    return [fact for fact, present in facts.items() if present]


async def check() -> int:
    """Run the four steps and return the exit code."""
    instance = Path(tempfile.mkdtemp(prefix="karen_whisperer_spike_"))
    try:
        session = await open_live_session(ScriptedTools({"lookup_product": JERKY}), instance)
    except Exception as exc:
        print(f"Could not open a session: {exc}")
        return 2

    async with session:
        told = await session.send(TELL)
        print(f'1. told:    tools={[call.name for call in told.tool_calls]}  "{told.reply}"')
        before = await session.send(ASK)
        print(f'2. control: "{before.reply}"')
        wiped = await session.reset()
        print(f"3. wiped:   backend confirmed every deletion: {wiped}")
        after = await session.send(ASK)
        print(f'4. after:   tools={[call.name for call in after.tool_calls]}  "{after.reply}"')

    error = told.error or before.error or after.error
    if error:
        print(f"\nCOULD NOT RUN: {error}")
        return 2
    if not remembers(before.reply):
        print("\nINCONCLUSIVE: the model did not repeat the facts even before the wipe.")
        return 2
    if not wiped or remembers(after.reply):
        print(f"\nNO: after the wipe the model still knows {remembers(after.reply)} (confirmed={wiped}).")
        return 1
    print(f"\nYES: before the wipe the model knew {remembers(before.reply)}; after it, nothing. Cases are isolated.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(check()))
