"""Evaluation code: dataset loaders, the classifier eval, the realtime text harness, scorers, judge and reports.

Only ``harness`` and ``live_suite`` import the conversation app (through
``karen_whisperer.upstream_hooks``), so they may only be imported after ``prepare_environment()``.
Every other module here is importable on its own.
"""

import os

from karen_whisperer.environment import configure


def prepare_environment() -> None:
    """Set up the environment for a live eval. Call before importing ``harness`` or ``live_suite``.

    Besides the usual configuration, the conversation app's memory is switched off so the prompt the
    model sees does not depend on what this machine has remembered.
    """
    configure()
    os.environ["REACHY_MINI_MEMORY_ENABLED"] = "0"
