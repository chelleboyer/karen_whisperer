"""Shared storage for the interaction signals and escalations recorded by the retail tools.

Writes are atomic (temp file, then rename) and errors propagate, so a tool can never report a
save that did not happen.
"""

import os
import json
import logging
import tempfile
from typing import Any
from pathlib import Path
from datetime import datetime, timezone

from karen_whisperer.paths import data_dir


logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def parse_timestamp(value: str) -> datetime:
    """Parse a stored ISO timestamp. Values written before timestamps carried a timezone are read as UTC."""
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def signal_file() -> Path:
    """Return the JSON file holding recorded signals."""
    return data_dir() / "signals.json"


def escalation_file() -> Path:
    """Return the JSON file holding escalations that were saved locally."""
    return data_dir() / "escalations.json"


def _load_list(path: Path) -> list[dict[str, Any]]:
    """Return the list stored in ``path``, or an empty list when the file does not exist. Raises if unreadable."""
    if not path.exists():
        return []
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, list):
        raise ValueError(f"{path.name} does not hold a list")
    return loaded


def _save_list(path: Path, items: list[dict[str, Any]]) -> None:
    """Replace ``path`` with ``items`` in one step, so a crash mid-write cannot leave half a file."""
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2, ensure_ascii=False)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def load_signals() -> list[dict[str, Any]]:
    """Load recorded signals. Raises when the file exists but cannot be read, so it is never overwritten blind."""
    return _load_list(signal_file())


def save_signals(signals: list[dict[str, Any]]) -> None:
    """Save recorded signals. Raises when the write fails."""
    path = signal_file()
    _save_list(path, signals)
    logger.debug("Saved %d signals to %s", len(signals), path)


def append_escalation(entry: dict[str, Any]) -> Path:
    """Add one escalation to the local escalation file and return the file. Raises when the write fails."""
    path = escalation_file()
    try:
        escalations = _load_list(path)
    except Exception as exc:
        # An unreadable log must not block a new escalation; keep the old file beside the new one.
        backup = path.with_name(f"{path.name}.unreadable")
        os.replace(path, backup)
        logger.error("Could not read %s (%s); moved it to %s", path, exc, backup.name)
        escalations = []
    escalations.append(entry)
    _save_list(path, escalations)
    return path
