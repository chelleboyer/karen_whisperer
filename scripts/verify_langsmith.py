#!/usr/bin/env python3
"""Verify LangSmith is configured by sending one run.

Usage:
    .venv\\Scripts\\python.exe scripts\\verify_langsmith.py
"""

import sys

from karen_whisperer.environment import load_env_files
from karen_whisperer.langsmith_client import build_client, project_name


def main() -> None:
    """Send one run to the configured project, or exit with what is missing."""
    load_env_files()
    try:
        client = build_client()
    except RuntimeError as exc:
        sys.exit(str(exc))

    project = project_name()
    try:
        client.create_run(
            name="karen_whisperer_verify",
            run_type="chain",
            inputs={"check": "verify_langsmith_script"},
            outputs={"status": "ok"},
            project_name=project,
        )
    except Exception as exc:
        sys.exit(f"LangSmith request failed: {exc}")
    print(f"Success: one run was sent to LangSmith project '{project}'.")
    print("Open https://smith.langchain.com and select that project to see it.")


if __name__ == "__main__":
    main()
