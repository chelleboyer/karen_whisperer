"""Karen Whisperer: a retail assistant for Reachy Mini, built on the Reachy Mini conversation app."""

import asyncio
import threading
from typing import Any

from karen_whisperer.environment import configure, instance_dir


configure()  # must run before the conversation app is imported; it reads the environment at import

from reachy_mini import ReachyMini, ReachyMiniApp  # noqa: E402
from reachy_mini_conversation_app.main import run as run_conversation, start_import_warmup  # noqa: E402
from reachy_mini_conversation_app.utils import parse_args  # noqa: E402

from karen_whisperer import upstream_hooks  # noqa: E402
from karen_whisperer.tracing import TurnTracer, build_turn_sink  # noqa: E402


class KarenWhisperer(ReachyMiniApp):  # type: ignore[misc]
    """The conversation app running the retail profile, with every turn logged and traced."""

    # The conversation app serves its own web UI on the settings server.
    custom_app_url = "http://0.0.0.0:7860/"
    dont_start_webserver = False

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Start preloading heavy imports while the robot and media initialize."""
        start_import_warmup()
        super().__init__(*args, **kwargs)

    def run(self, reachy_mini: ReachyMini, stop_event: threading.Event) -> None:
        """Run the conversation until the dashboard stops the app."""
        asyncio.set_event_loop(asyncio.new_event_loop())
        args, _ = parse_args()

        tracer = TurnTracer(build_turn_sink(upstream_hooks.describe_runtime))
        upstream_hooks.install(tracer)
        try:
            run_conversation(
                args,
                robot=reachy_mini,
                app_stop_event=stop_event,
                settings_app=self.settings_app,
                instance_path=str(instance_dir()),
            )
        finally:
            tracer.close()


def main() -> None:
    """Run the app from the command line."""
    app = KarenWhisperer()
    try:
        app.wrapped_run()
    except KeyboardInterrupt:
        app.stop()


if __name__ == "__main__":
    main()
