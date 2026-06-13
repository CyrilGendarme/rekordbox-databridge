"""Headless forwarder: send recent Rekordbox tracks to ssh-event-push."""

from __future__ import annotations

import json
import logging
import os
import platform
import signal
import subprocess
import sys
import time
from pathlib import Path

from src import RekordboxBridge
from src.rekordbox_data_pooling.models import TrackInfo
from main import rekordbox_startup_seq_and_launch_threads

logger = logging.getLogger(__name__)


class Forwarder:
    def __init__(self, target: str):
        self.target = target.strip()
        self.root_dir = Path(__file__).resolve().parents[1]
        self.bridge = RekordboxBridge()
        self.bridge.on_track_loaded = self._on_track_loaded

    def _client_send_script(self) -> Path:
        system = platform.system()
        if system == "Windows":
            return (
                self.root_dir
                / "submodules"
                / "ssh-event-push"
                / "windows"
                / "client-send.ps1"
            )
        if system == "Linux":
            return (
                self.root_dir
                / "submodules"
                / "ssh-event-push"
                / "linux"
                / "client-send.sh"
            )
        raise RuntimeError(f"unsupported OS: {system}")

    def _build_command(self, event: str) -> list[str]:
        script = self._client_send_script()
        system = platform.system()
        if system == "Windows":
            return [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-Server",
                self.target,
                "-Event",
                event,
            ]
        return ["bash", str(script), self.target, event]

    def _validate(self) -> None:
        if not self.target:
            raise RuntimeError("PRODJ_SSH_EVENT_TARGET is empty")
        script = self._client_send_script()
        if not script.exists():
            raise RuntimeError(f"client-send script not found: {script}")

    def _on_track_loaded(self, track: TrackInfo) -> None:
        event = json.dumps(
            {
                "type": "track_update",
                "rank": track.history_rank or 1,
                "track_id": track.track_id,
                "title": track.title,
                "artist": track.artist,
                "state": track.state.value,
                "played_at": track.last_played_at,
            },
            ensure_ascii=True,
        )

        try:
            result = subprocess.run(
                self._build_command(event),
                cwd=str(self.root_dir),
                text=True,
                capture_output=True,
                timeout=15,
            )
        except Exception as exc:
            logger.error("ssh-event-push send failed: %s", exc)
            return

        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            logger.error("ssh-event-push failed: %s", detail or result.returncode)

    def run(self) -> None:
        self._validate()

        def _shutdown(_sig, _frame):
            self.bridge.stop()
            sys.exit(0)

        signal.signal(signal.SIGINT, _shutdown)
        signal.signal(signal.SIGTERM, _shutdown)

        self.bridge.start()
        try:
            while True:
                time.sleep(1.0)
        finally:
            self.bridge.stop()


def main() -> None:
    level_name = os.environ.get("PRODJ_LOG_LEVEL", "ERROR").upper()
    level = getattr(logging, level_name, logging.ERROR)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    rekordbox_startup_seq_and_launch_threads()

    target = os.environ.get("PRODJ_SSH_EVENT_TARGET", "ssh-event-push-target")
    forwarder = Forwarder(target=target)
    forwarder.run()


if __name__ == "__main__":
    main()
