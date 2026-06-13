"""
Rekordbox bridge.

Responsibilities:
    - singleton lifecycle
    - database connection management
    - reading Rekordbox history
    - feeding snapshots into TrackStateMachine
"""

from __future__ import annotations

import atexit
import logging
from typing import Dict, List, Optional

from .db_reader import RekordboxDBReader
from .models import (
    Session,
    TrackInfo,
    TrackState,
    history_utc_to_local_sql,
)
from .state import TrackStateMachine

logger = logging.getLogger(__name__)


class RekordboxBridge:
    _instance: Optional["RekordboxBridge"] = None

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(
        self,
        db_path: Optional[str] = None,
        session: Optional[Session] = None,
    ):
        if getattr(self, "_initialized", False):
            return

        self._db = RekordboxDBReader(db_path)
        self.session = session
        self.state = TrackStateMachine()

        self._connected = False

        atexit.register(self.disconnect)

        self._initialized = True

    #
    # Lifecycle
    #

    def connect(self) -> bool:
        if self._connected:
            return True

        self._connected = self._db.connect()

        if not self._connected:
            logger.warning("Could not connect to Rekordbox database.")

        return self._connected

    def disconnect(self):
        try:
            self._db.disconnect()
        finally:
            self._connected = False

    def _read_history(self) -> Dict[int, TrackInfo]:
        since_time = self.session.since_sql_for_db() if self.session else None

        history = self._db.get_recent_history(
            limit=4,
            since_time=since_time,
        )

        if self.session:
            history = [h for h in history if self.session.allows(h.get("start_time"))]

        players: Dict[int, TrackInfo] = {}

        for rank, entry in enumerate(history, start=1):
            content_id = entry.get("content_id")

            if not content_id:
                continue

            track = self._db.get_track_by_id(content_id)

            if track is None:
                continue

            track.history_rank = rank
            track.source_deck = entry.get("source_deck")
            track.state = TrackState.LOADED

            track.last_played_at = history_utc_to_local_sql(
                entry.get("start_time")
            ) or entry.get("start_time")

            players[rank] = track

        return players

    def read_db_events(self) -> List[tuple[str, TrackInfo]]:
        """
        Read the latest Rekordbox history and feed it into the state machine.

        Returns:
            [
                ("track_loaded", track),
                ("track_changed", track),
                ...
            ]
        """

        if not self.connect():
            return []

        players = self._read_history()

        watermark = str(self._db.get_history_watermark() or "")

        return self.state.update(
            players=players,
            watermark=watermark,
        )

    @property
    def tracks(self) -> List[TrackInfo]:
        return self.state.tracks
