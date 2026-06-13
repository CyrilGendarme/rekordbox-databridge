"""Headless forwarder: send recent Rekordbox tracks to ssh-event-push."""

from __future__ import annotations

import json
import logging
import platform
import signal
import subprocess
import sys
import time
from pathlib import Path

from src.rekordbox_data_pooling.models import TrackInfo

logger = logging.getLogger(__name__)


class Forwarder:
    def __init__(self, target: str):
        self.target = target.strip()
        self.root_dir = Path(__file__).resolve().parents[1]
        self._validate()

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

    def ssh_event_push(self, event) -> None:
        track: TrackInfo = event["track"]
        ssh_event = json.dumps(
            {
                "type": "track_update",
                "rank": track.history_rank or 1,
                "track_id": track.track_id,
                "title": track.title,
                "artist": track.artist,
                "state": track.state.value,
                "played_at": event["timestamp"],
            },
            ensure_ascii=True,
        )

        try:
            result = subprocess.run(
                self._build_command(ssh_event),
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
