#!/usr/bin/env python3
"""Verify LangSmith is configured and that we can create a run.

Usage:
    .venv/Scripts/python.exe scripts/verify_langsmith.py

Requires: pip install langsmith
"""
import os
import sys

from karen_whisperer.environment import load_env_files


load_env_files()


def main() -> None:
    api_key = os.environ.get("LANGSMITH_API_KEY") or os.environ.get("LANGCHAIN_API_KEY")
    if not api_key or not api_key.strip():
        print("LANGSMITH_API_KEY (or LANGCHAIN_API_KEY) is not set.", file=sys.stderr)
        print("Set it in your .env or shell, then run this script again.", file=sys.stderr)
        sys.exit(1)

    project = os.environ.get("LANGSMITH_PROJECT", "karen_whisperer")

    try:
        from langsmith import Client
    except ImportError:
        print("langsmith is not installed. Run: pip install langsmith", file=sys.stderr)
        sys.exit(1)

    client = Client()
    try:
        client.create_run(
            name="karen_whisperer_verify",
            run_type="chain",
            inputs={"check": "verify_langsmith_script"},
            outputs={"status": "ok"},
            project_name=project,
        )
        print(f"Success: one run was sent to LangSmith project '{project}'.")
        print("Open https://smith.langchain.com and select that project to see it.")
    except Exception as e:
        print(f"LangSmith request failed: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
