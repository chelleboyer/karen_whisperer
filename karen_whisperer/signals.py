"""Shared storage for interaction signals recorded by the retail tools."""

import json
import logging
from typing import Any
from pathlib import Path

from karen_whisperer.paths import data_dir


logger = logging.getLogger(__name__)


def signal_file() -> Path:
    """Return the JSON file holding recorded signals."""
    return data_dir() / "signals.json"


def load_signals() -> list[dict[str, Any]]:
    """Load signals from the JSON file."""
    path = signal_file()
    if not path.exists():
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            loaded: list[dict[str, Any]] = json.load(f)
            return loaded
    except Exception as e:
        logger.error("Failed to load signals: %s", e)
        return []


def save_signals(signals: list[dict[str, Any]]) -> None:
    """Save signals to the JSON file."""
    path = signal_file()
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(signals, f, indent=2)
        logger.debug("Saved %d signals to %s", len(signals), path)
    except Exception as e:
        logger.error("Failed to save signals: %s", e)
