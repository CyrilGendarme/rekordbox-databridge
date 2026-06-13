"""
Rekordbox DataBridge — CLI entry point.
Run with:  python main.py
"""

import logging
import os
import signal
import sys
import threading
import time
from rich.console import Console

from src.rekordbox_data_pooling.models import Session
from src.runtime import rekordbox_startup_seq_and_launch_threads
from src.orchestrator import Orchestrator

console = Console()
stop_event = threading.Event()


def _shutdown(sig, frame):
    console.print("\n[red]Shutting down…[/]")
    stop_event.set()


def _configure_logging() -> None:
    level_name = os.environ.get("PRODJ_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def main():
    _configure_logging()
    rekordbox_startup_seq_and_launch_threads()

    orchestrator = Orchestrator()

    def _shutdown(sig, frame):
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    launch_scenario = os.environ.get("LAUNCH_SCENARIO", "NONE").upper()

    if launch_scenario == "LIVE_CONSOLE_DASHBOARD":
        from output.to_console import build_console_table

        orchestrator.subscribe(lambda event: console.print(build_console_table(event)))

    elif launch_scenario == "GUI":
        from src.gui.main_window import MainWindow

        app = MainWindow()
        app.run()

    elif launch_scenario == "SSH_EVENT_PUSH":
        from output.to_ssh_event_push import Forwarder

        forwarder = Forwarder(target="ssh-event-push-target")

        orchestrator.subscribe(lambda event: forwarder.ssh_event_push(event))

    while not stop_event.is_set():
        time.sleep(0.5)


if __name__ == "__main__":
    main()
