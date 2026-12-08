"""The only module that depends on reachy_mini_conversation_app internals.

Upstream has no plugin hook for observing a conversation, so two private functions are wrapped:

- ``ConversationHandler._emit_transcript`` sees every transcript the handler emits.
- ``core_tools._dispatch_tool_call`` runs every tool call: built-in, external and remote.

tests/test_upstream_hooks.py fails if a conversation app upgrade renames either.
"""

import time
import hashlib
import logging
from typing import Any, Protocol
from collections.abc import Callable, Awaitable
from importlib.metadata import version

from reachy_mini_conversation_app.tools import core_tools
from reachy_mini_conversation_app.config import config
from reachy_mini_conversation_app.conversation_handler import ConversationHandler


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

    ConversationHandler._emit_transcript = emit_transcript  # type: ignore[method-assign]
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
