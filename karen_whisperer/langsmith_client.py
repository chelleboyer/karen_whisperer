"""The one place that finds the LangSmith API key and builds a client. LangSmith is an optional dependency."""

import os
from typing import Any


DEFAULT_PROJECT = "karen_whisperer"


def langsmith_api_key() -> str | None:
    """Return the LangSmith API key from the environment, or ``None`` when it is not set."""
    for name in ("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"):
        value = (os.getenv(name) or "").strip()
        if value:
            return value
    return None


def project_name() -> str:
    """Return the LangSmith project that turns and verification runs are sent to."""
    return (os.getenv("LANGSMITH_PROJECT") or "").strip() or DEFAULT_PROJECT


def build_client() -> Any:
    """Return a ``langsmith.Client``. Raises ``RuntimeError`` naming the fix when the key or package is missing."""
    api_key = langsmith_api_key()
    if not api_key:
        raise RuntimeError("LANGSMITH_API_KEY is not set. Add it to .env (smith.langchain.com, Settings, API Keys).")
    try:
        from langsmith import Client
    except ImportError as exc:
        raise RuntimeError('langsmith is not installed. Run: uv pip install -e ".[evals]"') from exc
    return Client(api_key=api_key)
