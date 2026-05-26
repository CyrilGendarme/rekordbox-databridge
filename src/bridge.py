"""
High-level façade:
  - ProDJLinkListener  — polls Rekordbox history from master.db
  - RekordboxDBReader  — provides get_recent_history / get_track_by_id
"""

from __future__ import annotations

from copy import deepcopy
import logging
import threading
from typing import Callable, Dict, List, Optional

from .db_reader import RekordboxDBReader
from .models import Session, TrackInfo, TrackState
from .prodj_listener import ProDJLinkListener

logger = logging.getLogger(__name__)


class RekordboxBridge:
    """
    Main entry point for Rekordbox DataBridge.

    Callbacks
    ---------
    on_track_change(track)   — fired on every history update (most recent track)
    on_track_loaded(track)   — fired when the most recent track changes
    on_track_playing(track)  — not used in history mode (kept for API compat)
    on_master_change(track)  — not used in history mode (kept for API compat)
    """

    def __init__(
        self, db_path: Optional[str] = None, session: Optional[Session] = None
    ):
        self._db = RekordboxDBReader(db_path)
        self.session = session
        self._pdj = ProDJLinkListener(
            on_track_update=self._on_network_update,
            db_reader=self._db,
            session=self.session,
        )
        self._lock = threading.Lock()

        self._prev_ids:    Dict[int, Optional[int]] = {}
        self._prev_states: Dict[int, TrackState]    = {}
        self._session_tracks: List[TrackInfo] = []
        self.db_only = True

        self.on_track_change:  Optional[Callable[[TrackInfo], None]] = None
        self.on_track_loaded:  Optional[Callable[[TrackInfo], None]] = None
        self.on_track_playing: Optional[Callable[[TrackInfo], None]] = None
        self.on_master_change: Optional[Callable[[TrackInfo], None]] = None
        self.on_recording_started: Optional[Callable[[dict], None]] = None
        self.on_recording_stopped: Optional[Callable[[dict], None]] = None

        self._pdj.on_recording_started = self._on_recording_started
        self._pdj.on_recording_stopped = self._on_recording_stopped

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self):
        connected = self._db.connect()
        if not connected:
            logger.warning("DB not available — running without metadata.")
        if self.session:
            logger.info(
                "Session started at %s (tracks before this are ignored)",
                self.session.since_sql(),
            )
        else:
            logger.info(
                "Session filter disabled (showing recent history without cutoff)"
            )
        self._pdj.start()
        logger.info("RekordboxBridge started ✓")

    def stop(self):
        if self.session:
            try:
                self.session.end(list(self._session_tracks))
            except Exception as exc:
                logger.warning("Session end callback failed: %s", exc)
        self._pdj.stop()
        self._db.disconnect()
        logger.info("RekordboxBridge stopped.")

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self.stop()

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def active_players(self) -> Dict[int, TrackInfo]:
        """Returns {rank: TrackInfo} of recently played tracks."""
        return self._pdj.active_players

    @property
    def master_player(self) -> Optional[TrackInfo]:
        for track in self._pdj.active_players.values():
            if track.is_master:
                return track
        return None

    # ------------------------------------------------------------------
    # Internal callback
    # ------------------------------------------------------------------

    def _on_network_update(self, track: TrackInfo):
        """Called by the listener when the most-recent track changes."""
        pnum = track.history_rank or 1

        with self._lock:
            prev_id    = self._prev_ids.get(pnum)
            prev_state = self._prev_states.get(pnum)

            is_new_track = track.track_id and track.track_id != prev_id

            if is_new_track:
                enriched = self._db.get_track_by_id(track.track_id)
                if enriched:
                    enriched.history_rank = track.history_rank
                    enriched.source_deck = track.source_deck
                    enriched.last_played_at = track.last_played_at
                    enriched.state       = track.state
                    enriched.bpm         = track.bpm
                    enriched.pitch       = track.pitch
                    enriched.is_master   = track.is_master
                    enriched.is_on_air   = track.is_on_air
                    enriched.position_ms = track.position_ms
                    track = enriched

                self._session_tracks.append(deepcopy(track))
                self._prev_ids[pnum] = track.track_id
                logger.info("New track in history: %s", track)

                if self.on_track_loaded:
                    self.on_track_loaded(track)

            if track.state != prev_state:
                self._prev_states[pnum] = track.state

                if track.state == TrackState.PLAYING and self.on_track_playing:
                    self.on_track_playing(track)

                if track.is_master and self.on_master_change:
                    self.on_master_change(track)

        if self.on_track_change:
            self.on_track_change(track)

    def _on_recording_started(self, mixer_session: dict):
        if self.on_recording_started:
            self.on_recording_started(mixer_session)

    def _on_recording_stopped(self, mixer_session: dict):
        if self.on_recording_stopped:
            self.on_recording_stopped(mixer_session)
