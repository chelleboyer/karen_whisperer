"""Filesystem locations for data the app writes at runtime."""

import os
from pathlib import Path

from platformdirs import user_data_dir


PACKAGE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_ROOT.parent
DATA_DIR_ENV = "KAREN_WHISPERER_DATA_DIR"


def is_source_checkout() -> bool:
    """Return whether the package is running from a clone rather than an installed wheel."""
    return (REPO_ROOT / "pyproject.toml").is_file()


def data_dir() -> Path:
    """Return the directory for signals, escalations, logs and instance settings, creating it if needed."""
    override = os.getenv(DATA_DIR_ENV)
    if override:
        target = Path(override).expanduser()
    elif is_source_checkout():
        target = REPO_ROOT / "data"
    else:
        target = Path(user_data_dir("karen_whisperer", appauthor=False))
    target.mkdir(parents=True, exist_ok=True)
    return target
