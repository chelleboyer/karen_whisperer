"""Drive the real voice backend with typed text and record what the model does.

A session is opened with the same prompt, tools and audio settings the robot sends (built by upstream's
own code, through ``upstream_hooks``). Customer lines are sent as text. Every tool call the model makes
is answered by a ``ToolExecutor``: scripted results, or our real retail tools run in a throwaway data
directory. Audio the backend sends back is discarded; the reply is read from its transcript.

This module imports the conversation app, so import it only after ``environment.configure()``.
"""

import os
import copy
import json
import time
import shutil
import asyncio
import logging
import tempfile
from typing import Any, Protocol
from pathlib import Path
from contextlib import AbstractAsyncContextManager, contextmanager
from dataclasses import field, dataclass
from collections.abc import Callable, Iterable, Iterator

from reachy_mini_conversation_app.tools import core_tools

from karen_whisperer import upstream_hooks
from karen_whisperer.paths import DATA_DIR_ENV
from karen_whisperer.evaluation.datasets import RETAIL_TOOLS


logger = logging.getLogger(__name__)

SLACK_ENV = "SLACK_WEBHOOK_URL"
STUB_RESULT = {"status": "ok"}
DEFAULT_MAX_ROUNDS = 6
DEFAULT_TIMEOUT_S = 45.0
# The first of these after a line is sent marks the moment the robot would start to answer.
FIRST_OUTPUT_EVENTS = ("response.output_audio.delta", "response.output_audio_transcript.delta")

Connect = Callable[[], AbstractAsyncContextManager[Any]]


@dataclass
class ToolCallRecord:
    """One tool call the model made and the result it was given. ``round`` counts tool rounds within a turn."""

    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]
    round: int


@dataclass
class TurnResult:
    """What the model did with one customer line.

    ``latency_ms`` runs from sending the line to the first audio or transcript chunk of the reply, so it
    includes any tool calls made first and excludes speech-to-text. ``error`` is set when the harness
    itself failed (timeout, backend error, too many tool rounds), not when the model answered badly.
    """

    user_text: str
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    reply: str = ""
    latency_ms: int | None = None
    server_latency: dict[str, Any] | None = None
    error: str | None = None


class ToolExecutor(Protocol):
    """Answers the model's tool calls during an eval."""

    async def run(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Return the result to give the model for one tool call."""


class ScriptedTools:
    """Answer tool calls from fixtures. A list is consumed one result per call; its last entry then repeats."""

    def __init__(self, results: dict[str, dict[str, Any] | list[dict[str, Any]]] | None = None) -> None:
        """Take the scripted result, or list of results, for each tool name."""
        self._results = copy.deepcopy(results or {})
        self._calls: dict[str, int] = {}

    def has(self, name: str) -> bool:
        """Return whether a result is scripted for this tool."""
        return name in self._results

    async def run(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Return the scripted result for ``name``, or a neutral result for a tool that is not scripted."""
        scripted = self._results.get(name)
        if scripted is None:
            return dict(STUB_RESULT)
        if isinstance(scripted, list):
            index = min(self._calls.get(name, 0), len(scripted) - 1)
            self._calls[name] = self._calls.get(name, 0) + 1
            return copy.deepcopy(scripted[index]) if scripted else dict(STUB_RESULT)
        return copy.deepcopy(scripted)


@contextmanager
def isolated_tool_environment() -> Iterator[Path]:
    """Point the retail tools at a throwaway data directory and remove the Slack webhook, then restore both.

    A live eval must never write to the user's ``data/`` or post to the real Slack channel.
    """
    saved = {name: os.environ.get(name) for name in (DATA_DIR_ENV, SLACK_ENV)}
    data_dir = Path(tempfile.mkdtemp(prefix="karen_whisperer_eval_"))
    os.environ[DATA_DIR_ENV] = str(data_dir)
    os.environ.pop(SLACK_ENV, None)
    try:
        yield data_dir
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        shutil.rmtree(data_dir, ignore_errors=True)


class LiveRetailTools:
    """Run our own retail tools for real, inside ``isolated_tool_environment``; stub everything else.

    Robot movement, the camera, background-task tools and remote tools are never executed: they get a
    neutral result. ``scripted`` results take priority over a live tool of the same name.
    """

    def __init__(
        self,
        data_dir: Path,
        live: Iterable[str] = RETAIL_TOOLS,
        scripted: dict[str, dict[str, Any] | list[dict[str, Any]]] | None = None,
    ) -> None:
        """Take the isolated data directory, the retail tools to run for real, and any scripted overrides."""
        self._data_dir = data_dir
        self._live = frozenset(live)
        unknown = sorted(self._live - RETAIL_TOOLS)
        if unknown:
            raise ValueError(f"Only the retail tools can run live, not {unknown}")
        self._scripted = ScriptedTools(scripted)

    def _isolated(self) -> bool:
        """Return whether the tools would write to the eval's own directory and cannot reach Slack."""
        return os.environ.get(DATA_DIR_ENV) == str(self._data_dir) and not os.environ.get(SLACK_ENV)

    async def run(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Return the scripted result, the real retail tool's result, or a neutral result, in that order."""
        if self._scripted.has(name):
            return await self._scripted.run(name, arguments)
        if name not in self._live:
            return dict(STUB_RESULT)
        if not self._isolated():
            return {"error": "eval harness: retail tools only run inside isolated_tool_environment()"}
        tool = core_tools.get_tools().get(name)
        if tool is None:
            return {"error": f"unknown tool: {name}"}
        try:
            result = await tool(None, **arguments)
        except Exception as exc:  # the same net the conversation app puts under every tool
            return {"error": f"{type(exc).__name__}: {exc}"}
        return result if isinstance(result, dict) else {"result": result}


def _parse_arguments(raw: Any) -> dict[str, Any]:
    """Decode a tool call's JSON arguments. Anything that is not a JSON object becomes ``{}``."""
    try:
        parsed = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _error_text(event: Any) -> str:
    """Describe a backend ``error`` event."""
    error = getattr(event, "error", None)
    message = getattr(error, "message", None) or str(error or event)
    code = getattr(error, "code", None)
    return f"backend error: {message}" + (f" ({code})" if code else "")


class RealtimeSession:
    """One realtime session with the voice backend. Use as ``async with``, then ``await session.send(text)``.

    The hosted backend rate-limits new sessions, so one session can serve many eval cases: call
    ``reset()`` between cases to delete everything said so far, and set ``tools`` to the next case's
    executor. The backend confirms each deletion, and a wiped session no longer knows what was said
    (``scripts/check_conversation_reset.py`` checks this).
    """

    def __init__(
        self,
        tools: ToolExecutor,
        *,
        session_config: dict[str, Any],
        connect: Connect,
        needs_response: Callable[[str], bool],
        max_rounds: int = DEFAULT_MAX_ROUNDS,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        """Take the tool executor, the session config to send, and how to open the connection."""
        self.tools = tools
        self._session_config = session_config
        self._item_ids: list[str] = []
        self._connect = connect
        self._needs_response = needs_response
        self._max_rounds = max_rounds
        self._timeout_s = timeout_s
        self._manager: AbstractAsyncContextManager[Any] | None = None
        self._connection: Any = None

    async def __aenter__(self) -> "RealtimeSession":
        """Open the connection and configure the session."""
        self._manager = self._connect()
        self._connection = await self._manager.__aenter__()
        try:
            await self._connection.session.update(session=self._session_config)
        except BaseException:
            await self._manager.__aexit__(None, None, None)
            raise
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        """Close the connection."""
        manager, self._manager, self._connection = self._manager, None, None
        if manager is not None:
            await manager.__aexit__(*exc_info)

    def _note_item(self, event: Any) -> None:
        """Remember the id of any conversation item an event mentions, so ``reset`` can delete it."""
        item_id = getattr(getattr(event, "item", None), "id", None)
        if isinstance(item_id, str) and item_id and item_id not in self._item_ids:
            self._item_ids.append(item_id)

    async def reset(self, quiet_s: float = 1.0, confirm_s: float = 10.0) -> bool:
        """Delete every conversation item so the next case starts clean. Returns whether the backend confirmed all.

        Late events are drained first (a tool result sent without a follow-up response is echoed after
        the turn has returned). A ``False`` result means the session may still hold context: replace it.
        """
        connection = self._connection
        if connection is None:
            return False
        try:
            while True:  # drain what the last turn left behind
                try:
                    self._note_item(await asyncio.wait_for(connection.recv(), quiet_s))
                except TimeoutError:
                    break
            outstanding = set(self._item_ids)
            self._item_ids = []
            for item_id in outstanding:
                await connection.conversation.item.delete(item_id=item_id)
            deadline = time.monotonic() + confirm_s
            while outstanding:
                event = await asyncio.wait_for(connection.recv(), max(0.01, deadline - time.monotonic()))
                if event.type == "conversation.item.deleted":
                    outstanding.discard(str(getattr(event, "item_id", "")))
                elif event.type == "error":
                    logger.warning("Session reset failed: %s", _error_text(event))
                    return False
        except Exception as exc:
            logger.warning("Session reset failed: %s: %s", type(exc).__name__, exc)
            return False
        return True

    async def send(self, text: str) -> TurnResult:
        """Send one customer line and return everything the model did before it finished answering."""
        result = TurnResult(user_text=text)
        if self._connection is None:
            result.error = "session is not open"
            return result
        try:
            await asyncio.wait_for(self._run_turn(text, result), self._timeout_s)
        except TimeoutError:
            result.error = f"no final response within {self._timeout_s:g} seconds"
        except Exception as exc:
            result.error = f"{type(exc).__name__}: {exc}"
        return result

    async def _run_turn(self, text: str, result: TurnResult) -> None:
        """Send the line, answer tool calls round by round, and stop at the response that calls no tool."""
        connection = self._connection
        await connection.conversation.item.create(
            item={"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}
        )
        sent_at = time.monotonic()
        await connection.response.create()

        pending: list[tuple[str, str, dict[str, Any]]] = []
        replies: list[str] = []
        rounds = 0
        try:
            async for event in connection:
                self._note_item(event)
                kind = event.type
                if kind in FIRST_OUTPUT_EVENTS:
                    if result.latency_ms is None:
                        result.latency_ms = int((time.monotonic() - sent_at) * 1000)
                elif kind == "response.function_call_arguments.done":
                    call_id = str(getattr(event, "call_id", "") or f"call_{len(result.tool_calls) + len(pending)}")
                    pending.append((call_id, str(getattr(event, "name", "")), _parse_arguments(event.arguments)))
                elif kind == "response.output_audio_transcript.done":
                    replies.append(str(getattr(event, "transcript", "") or ""))
                elif kind == "error":
                    result.error = _error_text(event)
                    return
                elif kind == "response.done":
                    response = getattr(event, "response", None)
                    result.server_latency = (
                        upstream_hooks.turn_latency(getattr(response, "metadata", None)) or result.server_latency
                    )
                    if getattr(response, "status", None) == "failed":
                        result.error = f"backend response failed: {getattr(response, 'status_details', None)}"
                        return
                    if not pending:
                        return
                    rounds += 1
                    if rounds > self._max_rounds:
                        result.error = f"model kept calling tools after {self._max_rounds} rounds"
                        return
                    if not await self._answer_tool_calls(pending, rounds, result):
                        return
                    pending = []
                    await connection.response.create()
            result.error = result.error or "connection closed before the response finished"
        finally:
            result.reply = " ".join(reply.strip() for reply in replies if reply.strip())

    async def _answer_tool_calls(
        self, calls: list[tuple[str, str, dict[str, Any]]], round_number: int, result: TurnResult
    ) -> bool:
        """Run one round of tool calls and send the results. Returns whether the model should respond again.

        Mirrors the robot: one output per call, then a single follow-up response when any tool in the
        round errored or is a tool the model speaks after.
        """
        follow_up = False
        for call_id, name, arguments in calls:
            tool_result = await self.tools.run(name, arguments)
            result.tool_calls.append(ToolCallRecord(name, arguments, tool_result, round_number))
            await self._connection.conversation.item.create(
                item={"type": "function_call_output", "call_id": call_id, "output": json.dumps(tool_result)}
            )
            if "error" in tool_result or self._needs_response(name):
                follow_up = True
        return follow_up


class RateLimited(RuntimeError):
    """The voice backend refused a new session for now. ``retry_after_s`` is how long it asked us to wait."""

    def __init__(self, retry_after_s: float, reason: str = "") -> None:
        """Record the wait the backend asked for and its stated reason."""
        super().__init__(
            f"voice backend rate limit ({reason or 'no reason given'}); retry after {retry_after_s:.0f} s"
        )
        self.retry_after_s = retry_after_s
        self.reason = reason


def rate_limit_from(exc: BaseException) -> RateLimited | None:
    """Return a ``RateLimited`` when ``exc`` is an HTTP 429 from the session allocator, else ``None``."""
    response: Any = getattr(exc, "response", None)
    if response is None or getattr(response, "status_code", None) != 429:
        return None
    try:
        detail = response.json().get("detail") or {}
    except Exception:
        detail = {}
    detail = detail if isinstance(detail, dict) else {}
    try:
        retry_after = float(detail.get("retry_after_s") or response.headers.get("retry-after") or 60)
    except (TypeError, ValueError):
        retry_after = 60.0
    return RateLimited(retry_after, str(detail.get("reason") or detail.get("code") or ""))


async def open_live_session(
    tools: ToolExecutor,
    instance_path: Path,
    *,
    reachy_mini: Any | None = None,
    max_rounds: int = DEFAULT_MAX_ROUNDS,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> RealtimeSession:
    """Allocate a session on the voice backend and return it, not yet entered.

    ``instance_path`` should be an empty directory, so no saved memories or tool overrides from this
    machine reach the prompt. Raises ``RateLimited`` when the backend asks us to slow down.
    """
    try:
        client, connect_query = await upstream_hooks.open_realtime_client(reachy_mini)
    except Exception as exc:
        limited = rate_limit_from(exc)
        if limited is None:
            raise
        raise limited from exc
    session_config = upstream_hooks.realtime_session_config(instance_path)
    connect_kwargs: dict[str, Any] = {"extra_query": connect_query} if connect_query else {}

    def connect() -> AbstractAsyncContextManager[Any]:
        manager: AbstractAsyncContextManager[Any] = client.realtime.connect(**connect_kwargs)
        return manager

    return RealtimeSession(
        tools,
        session_config=session_config,
        connect=connect,
        needs_response=upstream_hooks.tool_needs_response,
        max_rounds=max_rounds,
        timeout_s=timeout_s,
    )


async def send_lines(lines: list[str], session: RealtimeSession) -> list[TurnResult]:
    """Send ``lines`` in order through an open session. Stops after a turn the harness could not complete."""
    turns: list[TurnResult] = []
    for line in lines:
        turn = await session.send(line)
        turns.append(turn)
        if turn.error:
            break
    return turns


async def run_conversation(lines: list[str], session: RealtimeSession) -> list[TurnResult]:
    """Open ``session``, send ``lines`` in order, and close it. A session that cannot open is a harness error."""
    turns: list[TurnResult] = []
    try:
        async with session:
            turns = await send_lines(lines, session)
    except Exception as exc:
        logger.warning("Realtime session failed: %s", exc)
        unsent = lines[len(turns)] if len(turns) < len(lines) else ""
        turns.append(TurnResult(user_text=unsent, error=f"session failed: {type(exc).__name__}: {exc}"))
    return turns
