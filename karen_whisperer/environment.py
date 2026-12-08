"""Environment setup that must happen before reachy_mini_conversation_app is imported.

The conversation app reads its configuration from the environment at import time, so this
module must not import it.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

from karen_whisperer.paths import REPO_ROOT, PACKAGE_ROOT, data_dir, is_source_checkout


DEFAULT_PROFILE = "retail_assistant"
PROFILES_DIRECTORY = PACKAGE_ROOT / "profiles"
TOOLS_DIRECTORY = PACKAGE_ROOT / "tools"


def instance_dir() -> Path:
    """Return this app's own settings directory, kept apart from the stock conversation app's."""
    target = data_dir() / "instance"
    target.mkdir(parents=True, exist_ok=True)
    return target


def env_files() -> list[Path]:
    """Return the .env files to load, most specific first."""
    candidates = [data_dir() / ".env"]
    if is_source_checkout():
        candidates.insert(0, REPO_ROOT / ".env")
    return [path for path in candidates if path.is_file()]


def load_env_files() -> None:
    """Load our .env files. Values already present in the process environment win."""
    for path in env_files():
        load_dotenv(dotenv_path=path, override=False)
    # The LangSmith client reads LANGCHAIN_API_KEY; accept the newer name too.
    if os.getenv("LANGSMITH_API_KEY") and not os.getenv("LANGCHAIN_API_KEY"):
        os.environ["LANGCHAIN_API_KEY"] = os.environ["LANGSMITH_API_KEY"]


def configure() -> None:
    """Load our .env and point the conversation app at our profile and tools."""
    load_env_files()

    os.environ.setdefault("REACHY_MINI_EXTERNAL_PROFILES_DIRECTORY", str(PROFILES_DIRECTORY))
    os.environ.setdefault("REACHY_MINI_EXTERNAL_TOOLS_DIRECTORY", str(TOOLS_DIRECTORY))
    os.environ.setdefault("REACHY_MINI_CUSTOM_PROFILE", DEFAULT_PROFILE)
    # The conversation app would otherwise search upward from the working directory
    # for any .env and let it override the values above.
    os.environ.setdefault("REACHY_MINI_SKIP_DOTENV", "1")
