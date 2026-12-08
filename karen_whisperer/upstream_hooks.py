"""The only module that depends on reachy_mini_conversation_app internals.

Upstream has no plugin hook for observing a conversation, so two private functions are wrapped:

- ``ConversationHandler._emit_transcript`` sees every transcript the handler emits.
- ``core_tools._dispatch_tool_call`` runs every tool call: built-in, external and remote.

The eval harness must show the model exactly what the robot shows it, so it reuses upstream's own
session code instead of rebuilding it. These are called unbound on a small stand-in object:

- ``HuggingFaceRealtimeHandler._build_realtime_client`` allocates the hosted session.
- ``HuggingFaceRealtimeHandler._get_session_config`` builds the prompt, tools, voice and audio formats.
- ``HuggingFaceRealtimeHandler.get_current_voice`` and ``_resolve_backend_voice`` pick the voice.
- ``huggingface_realtime._parse_turn_latency`` reads the server's stage timings.

tests/test_upstream_hooks.py fails if a conversation app upgrade renames or reshapes any of them.
"""

import time
import hashlib
import logging
from types import SimpleNamespace
from typing import Any, Protocol
from pathlib import Path
from collections.abc import Callable, Awaitable
from importlib.metadata import version

from reachy_mini_conversation_app import huggingface_realtime
from reachy_mini_conversation_app.tools import core_tools
from reachy_mini_conversation_app.config import config
from reachy_mini_conversation_app.conversation_handler import ConversationHandler
from reachy_mini_conversation_app.huggingface_realtime import HuggingFaceRealtimeHandler


logger = logging.getLogger(__name__)


class ConversationObserver(Protocol):
    """Receives conversation events. Calls come from the realtime loop, so they must return quickly."""

    def on_transcript(self, role: str, text: str) -> None:
        """Handle one completed user or assistant utterance."""

    def on_tool_call(
        self, name: str, arguments: dict[str, Any], result: dict[str, Any], started_at: float, ended_at: float
    ) -> None:
        """Handle one finished tool call. Times are ``time.time()`` seconds."""


_installed = False


def install(observer: ConversationObserver) -> None:
    """Route transcripts and tool calls to ``observer``. Later calls are ignored."""
    global _installed
    if _installed:
        return

    original_emit: Callable[..., None] = ConversationHandler._emit_transcript
    original_dispatch: Callable[..., Awaitable[dict[str, Any]]] = core_tools._dispatch_tool_call

    def emit_transcript(self: ConversationHandler, role: str, text: str, final: bool = True) -> None:
        original_emit(self, role, text, final)
        if final and text:
            try:
                observer.on_transcript(role, text)
            except Exception as exc:
                logger.warning("Conversation observer failed on a %s transcript: %s", role, exc)

    async def dispatch_tool_call(
        tool_name: str, args: dict[str, Any], deps: core_tools.ToolDependencies
    ) -> dict[str, Any]:
        # The background tool manager is injected into the arguments and is not JSON.
        arguments = {key: value for key, value in args.items() if key != "tool_manager"}
        started_at = time.time()
        result = await original_dispatch(tool_name, args, deps)
        try:
            observer.on_tool_call(tool_name, arguments, result, started_at, time.time())
        except Exception as exc:
            logger.warning("Conversation observer failed on tool call %s: %s", tool_name, exc)
        return result

    ConversationHandler._emit_transcript = emit_transcript
    core_tools._dispatch_tool_call = dispatch_tool_call
    _installed = True
    logger.info("Conversation observer installed")


def describe_runtime() -> dict[str, Any]:
    """Return what a trace needs to be comparable later: profile, prompt version, tools on offer, backend."""
    profile = config.REACHY_MINI_CUSTOM_PROFILE or "default"
    profile_file = config.resolve_profile_dir(profile) / "profile.md"
    prompt_version = hashlib.sha256(profile_file.read_bytes()).hexdigest()[:12] if profile_file.is_file() else None
    return {
        "profile": profile,
        "prompt_version": prompt_version,
        "tools_offered": sorted(core_tools.get_tools()),
        "model_version": (
            f"reachy_mini_conversation_app {version('reachy_mini_conversation_app')}"
            f" / huggingface {config.HF_REALTIME_CONNECTION_MODE}"
        ),
    }


class _NoDaemon:
    """Stands in for the daemon client when no robot is attached, so no hardware id is sent."""

    def get_status(self, wait: bool = False) -> Any:
        """Fail the way an unreachable daemon does; upstream then leaves the hardware id out."""
        raise ConnectionError("no robot attached to this session")


class _SessionStandIn:
    """Supplies only what the upstream session methods read from a handler: no audio, no robot, no UI."""

    _voice_override = None
    get_current_voice = HuggingFaceRealtimeHandler.get_current_voice
    _resolve_backend_voice = HuggingFaceRealtimeHandler._resolve_backend_voice

    def __init__(self, instance_path: Path | None = None, reachy_mini: Any | None = None) -> None:
        """Create the stand-in. Pass a connected ``ReachyMini`` to send the robot's real hardware id."""
        self.instance_path = instance_path
        self.deps = SimpleNamespace(reachy_mini=reachy_mini or SimpleNamespace(client=_NoDaemon()))
        self._realtime_connect_query: dict[str, str] = {}


async def open_realtime_client(reachy_mini: Any | None = None) -> tuple[Any, dict[str, str]]:
    """Allocate a voice backend session as the robot does. Returns the ``AsyncOpenAI`` client and connect query."""
    stand_in = _SessionStandIn(reachy_mini=reachy_mini)
    client = await HuggingFaceRealtimeHandler._build_realtime_client(stand_in)
    return client, dict(stand_in._realtime_connect_query or {})


def realtime_session_config(instance_path: Path, tool_specs: list[Any] | None = None) -> dict[str, Any]:
    """Return the exact session config the robot sends: prompt, tools, voice and audio formats."""
    core_tools.initialize_tools(instance_path=instance_path)
    specs = core_tools.get_tool_specs() if tool_specs is None else tool_specs
    return dict(HuggingFaceRealtimeHandler._get_session_config(_SessionStandIn(instance_path), specs))


def tool_needs_response(name: str) -> bool:
    """Return whether the model is asked to speak after this tool's result. Unknown tools always are."""
    tool = core_tools.get_tools().get(name)
    return tool is None or bool(tool.needs_response)


def turn_latency(metadata: dict[str, str] | None) -> dict[str, Any] | None:
    """Return the stage timings (ms) the voice backend attaches to ``response.done``, when present."""
    latency: dict[str, Any] | None = huggingface_realtime._parse_turn_latency(metadata)
    return latency
