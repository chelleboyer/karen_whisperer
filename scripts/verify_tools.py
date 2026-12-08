#!/usr/bin/env python3
"""List the tools the active profile offers the model, as the conversation app would load them.

Usage:
    .venv\\Scripts\\python.exe scripts\\verify_tools.py

Nothing is called: tools such as escalate_to_slack have real side effects.
"""

import sys

from karen_whisperer.environment import DEFAULT_PROFILE, configure


configure()

from reachy_mini_conversation_app.tools import core_tools  # noqa: E402
from reachy_mini_conversation_app.config import config  # noqa: E402
from reachy_mini_conversation_app.profile_store import read_profile  # noqa: E402


def main() -> None:
    """Print every registered tool and fail if the profile lists one that did not load."""
    profile = config.REACHY_MINI_CUSTOM_PROFILE or DEFAULT_PROFILE
    expected = list(read_profile(profile).default_tools)
    core_tools.initialize_tools(instance_path=None)
    registered = core_tools.get_tools()

    print(f"Profile: {profile}")
    print(f"Tools directory: {config.TOOLS_DIRECTORY}\n")
    for spec in core_tools.get_tool_specs():
        parameters = spec["parameters"]
        print(f"  {spec['name']}")
        print(f"    {spec['description'][:90]}")
        print(f"    params: {list(parameters.get('properties', {}))}  required: {parameters.get('required', [])}")

    missing = [name for name in expected if name not in registered]
    print(f"\n{len(registered)} tools registered, {len(expected)} listed in profile.md.")
    if missing:
        sys.exit(f"MISSING: {missing}")
    print("All tools listed in the profile are registered.")


if __name__ == "__main__":
    main()
