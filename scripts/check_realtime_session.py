#!/usr/bin/env python3
"""Check that the hosted voice backend can be driven by typed text, with no robot code running.

Opens a realtime session with the same prompt and tools the robot sends, types one customer line,
and prints every event until the model has answered or called a tool. The live evals depend on this.

Usage:
    .venv\\Scripts\\python.exe scripts\\check_realtime_session.py
    .venv\\Scripts\\python.exe scripts\\check_realtime_session.py --robot    # send the real robot's hardware id
    .venv\\Scripts\\python.exe scripts\\check_realtime_session.py --text "What are your hours?"

Needs `hf auth login` or HF_TOKEN. Tools are not executed. Exits 0 when a tool call or a spoken
reply came back, 1 otherwise.
"""

import os
import sys
import asyncio
import argparse
import tempfile
from typing import Any
from pathlib import Path

from karen_whisperer.environment import configure


configure()
os.environ["REACHY_MINI_MEMORY_ENABLED"] = "0"  # the prompt must not depend on this machine's saved memories

from karen_whisperer import upstream_hooks  # noqa: E402


DEFAULT_TEXT = "Do you have windshield washer fluid?"
TIMEOUT_SECONDS = 45.0


async def check(text: str, reachy_mini: Any | None) -> bool:
    """Run one typed turn and return whether the model called a tool or replied."""
    client, connect_query = await upstream_hooks.open_realtime_client(reachy_mini)
    print(f"Session allocated ({'with' if reachy_mini else 'without'} a robot hardware id).")
    session = upstream_hooks.realtime_session_config(Path(tempfile.mkdtemp(prefix="karen_whisperer_spike_")))
    print(f"Session config: voice={session['audio']['output']['voice']!r}, {len(session['tools'])} tools.")

    function_calls: list[tuple[str, str]] = []
    transcripts: list[str] = []
    counts: dict[str, int] = {}
    connect_kwargs: dict[str, Any] = {"extra_query": connect_query} if connect_query else {}
    async with client.realtime.connect(**connect_kwargs) as connection:
        await connection.session.update(session=session)
        await connection.conversation.item.create(
            item={"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}
        )
        await connection.response.create()
        print(f'Sent: "{text}"\nEvents:')
        async for event in connection:
            counts[event.type] = counts.get(event.type, 0) + 1
            if event.type.endswith(".delta"):
                continue  # audio and transcript chunks; counted, not printed
            print(f"  {event.type}")
            if event.type == "response.function_call_arguments.done":
                function_calls.append((str(getattr(event, "name", None)), str(getattr(event, "arguments", None))))
            elif event.type == "response.output_audio_transcript.done":
                transcripts.append(str(getattr(event, "transcript", "")))
            elif event.type == "error":
                print(f"    {getattr(event, 'error', event)}")
                break
            elif event.type == "response.done":
                metadata = getattr(getattr(event, "response", None), "metadata", None)
                print(f"    server latency: {upstream_hooks.turn_latency(metadata)}")
                break

    print("\nEvent counts:", dict(sorted(counts.items())))
    for name, arguments in function_calls:
        print(f"TOOL CALL  {name}  {arguments}")
    for transcript in transcripts:
        print(f'REPLY      "{transcript}"')
    return bool(function_calls or transcripts)


def main() -> None:
    """Parse the arguments, run the check and exit 0 when the backend answered."""
    parser = argparse.ArgumentParser(description="Check that the voice backend answers typed text.")
    parser.add_argument("--text", default=DEFAULT_TEXT, help="The customer line to type.")
    parser.add_argument("--robot", action="store_true", help="Connect to the robot and send its hardware id.")
    args = parser.parse_args()

    reachy_mini = None
    if args.robot:
        from reachy_mini import ReachyMini  # needs the daemon: robot on USB and Reachy Mini Control open

        reachy_mini = ReachyMini()
    try:
        answered = asyncio.run(asyncio.wait_for(check(args.text, reachy_mini), TIMEOUT_SECONDS))
    except TimeoutError:
        sys.exit(f"No answer within {TIMEOUT_SECONDS:.0f} seconds.")
    except Exception as exc:
        sys.exit(f"The session could not be opened or used: {type(exc).__name__}: {exc}")
    if not answered:
        sys.exit("The session opened, but the model neither called a tool nor replied to typed text.")
    print("\nOK: the voice backend can be driven by typed text.")


if __name__ == "__main__":
    main()
