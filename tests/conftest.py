"""Test setup: isolate runtime data, then configure the environment before upstream is imported."""

import os
import tempfile


os.environ["KAREN_WHISPERER_DATA_DIR"] = tempfile.mkdtemp(prefix="karen_whisperer_tests_")
os.environ["LANGSMITH_LIVE_LOGGING"] = "0"

from karen_whisperer.environment import configure  # noqa: E402


configure()
