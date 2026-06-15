"""Headless forwarder: send recent Rekordbox tracks to ssh-event-push."""

from __future__ import annotations

import json
import logging
import platform
import subprocess
from pathlib import Path

from src.rekordbox_data_pooling.models import TrackInfo

logger = logging.getLogger(__name__)

SSH_EVENT_PUSH_TARGET = "sh-event-push-target"


class Forwarder:
    _instance: Forwarder | None = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        # Prevent re-initialization on every call
        if getattr(self, "_initialized", False):
            return

        self.root_dir = Path(__file__).resolve().parents[1]
        self._validate()

        self._initialized = True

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
                SSH_EVENT_PUSH_TARGET,
                "-Event",
                event,
            ]
        return ["bash", str(script), SSH_EVENT_PUSH_TARGET, event]

    def _validate(self) -> None:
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
