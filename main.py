"""
Rekordbox DataBridge — CLI entry point.
Run with:  python main.py
"""

import argparse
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
    sys.exit(0)


def _configure_logging() -> None:
    level_name = os.environ.get("PRODJ_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Rekordbox DataBridge")
    parser.add_argument(
        "--collection-gui",
        action="store_true",
        help="show a GUI listing the collection; each track can be pushed as a caught track",
    )
    return parser.parse_args()


def main():
    args = _parse_args()
    _configure_logging()
    launch_scenario = os.environ.get("LAUNCH_SCENARIO", "NONE").upper()
    collection_only = args.collection_gui and launch_scenario == "NONE"
    if not collection_only:
        # The standalone collection browser only reads the DB; no need to launch Rekordbox.
        rekordbox_startup_seq_and_launch_threads()

    orchestrator = Orchestrator()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    # Track events to the OBS middlewares on the LAN (auto-discovered, no IP to
    # configure). On in every scenario; set EVENT_NETWORK=0 to disable.
    if not collection_only and os.environ.get("EVENT_NETWORK", "1") != "0":
        from output.to_network import NetworkEventPublisher

        orchestrator.subscribe(NetworkEventPublisher().publish_track_event)

    if launch_scenario == "LIVE_CONSOLE_DASHBOARD":
        from output.to_console import build_console_table

        orchestrator.subscribe(lambda event: console.print(build_console_table(event)))

    elif launch_scenario == "GUI":
        from src.gui.main_window import MainWindow
        from output.to_ssh_event_push import Forwarder

        app = MainWindow()
        if args.collection_gui:
            from src.gui.collection_window import CollectionWindow

            CollectionWindow(on_push=orchestrator.push_track, master=app.root)
        app.run()

    elif launch_scenario == "SSH_EVENT_PUSH":
        from output.to_ssh_event_push import Forwarder

        forwarder = Forwarder()

        orchestrator.subscribe(lambda event: forwarder.ssh_event_push(event))

    if args.collection_gui and launch_scenario != "GUI":
        from src.gui.collection_window import CollectionWindow

        CollectionWindow(on_push=orchestrator.push_track).run()
        return

    while not stop_event.is_set():
        time.sleep(0.5)


if __name__ == "__main__":
    main()
