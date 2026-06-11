"""
High-level façade:
    - internal poll loop  — polls Rekordbox history from master.db
  - RekordboxDBReader  — provides get_recent_history / get_track_by_id
"""

from __future__ import annotations

from copy import deepcopy
import logging
import threading
from typing import Callable, Dict, List, Optional

from .db_reader import RekordboxDBReader
from .models import Session, TrackInfo, TrackState, history_utc_to_local_sql

logger = logging.getLogger(__name__)
POLL_INTERVAL = 1.0


class _ListenerCompat:
    """Backward-compatible bridge._pdj view for legacy callers/tests."""

    def __init__(self, bridge: "RekordboxBridge"):
        self._bridge = bridge

    def start(self):
        self._bridge._start_poll_thread()

    def stop(self):
        self._bridge._stop_event.set()

    @property
    def active_players(self) -> Dict[int, TrackInfo]:
        return self._bridge.active_players

    @active_players.setter
    def active_players(self, value: Dict[int, TrackInfo]) -> None:
        with self._bridge._lock:
            self._bridge._players = dict(value)

    @property
    def _last_watermark(self) -> str:
        return self._bridge._last_watermark

    @_last_watermark.setter
    def _last_watermark(self, value: str) -> None:
        self._bridge._last_watermark = value

    def _poll_once(self):
        self._bridge._poll_once()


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
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._prev_ids:    Dict[int, Optional[int]] = {}
        self._prev_states: Dict[int, TrackState]    = {}
        self._players: Dict[int, TrackInfo] = {}
        self._session_tracks: List[TrackInfo] = []
        self._last_watermark: str = ""
        self._last_mixer_signature: Optional[tuple] = None
        self._recording_active: Optional[bool] = None
        self.db_only = True
        self._pdj = _ListenerCompat(self)

        self.on_track_change:  Optional[Callable[[TrackInfo], None]] = None
        self.on_track_loaded:  Optional[Callable[[TrackInfo], None]] = None
        self.on_track_playing: Optional[Callable[[TrackInfo], None]] = None
        self.on_master_change: Optional[Callable[[TrackInfo], None]] = None
        self.on_recording_started: Optional[Callable[[dict], None]] = None
        self.on_recording_stopped: Optional[Callable[[dict], None]] = None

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
        self._start_poll_thread()
        logger.info("RekordboxBridge started ✓")

    def stop(self):
        if self.session:
            try:
                self.session.end(list(self._session_tracks))
            except Exception as exc:
                logger.warning("Session end callback failed: %s", exc)
        self._stop_event.set()
        self._db.disconnect()
        logger.info("RekordboxBridge stopped.")

    def _start_poll_thread(self):
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._poll_loop,
            name="rekordbox-bridge-poll",
            daemon=True,
        )
        self._thread.start()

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
        with self._lock:
            return dict(self._players)

    @property
    def master_player(self) -> Optional[TrackInfo]:
        for track in self.active_players.values():
            if track.is_master:
                return track
        return None

    def _poll_loop(self):
        while not self._stop_event.is_set():
            try:
                self._poll_once()
            except Exception as exc:
                logger.debug("Poll error: %s", exc)
            self._stop_event.wait(POLL_INTERVAL)

    def _poll_once(self):
        # Reconnect each poll: Rekordbox writes via WAL and our handle may be stale.
        self._db.disconnect()
        if not self._db.connect():
            logger.warning("_poll_once: could not connect to DB")
            return

        self._poll_mixer_session()

        since_time = self.session.since_sql_for_db() if self.session else None
        history = self._db.get_recent_history(limit=4, since_time=since_time)
        if self.session:
            history = [h for h in history if self.session.allows(h.get("start_time"))]

        if not history:
            return

        watermark = str(self._db.get_history_watermark() or "")
        if watermark <= self._last_watermark:
            return
        self._last_watermark = watermark

        fresh: Dict[int, TrackInfo] = {}
        for rank, entry in enumerate(history, start=1):
            content_id = entry.get("content_id")
            if not content_id:
                continue
            track = self._db.get_track_by_id(content_id)
            if not track:
                continue
            track.history_rank = rank
            track.source_deck = entry.get("source_deck")
            track.state = TrackState.LOADED
            track.last_played_at = history_utc_to_local_sql(
                entry.get("start_time")
            ) or entry.get("start_time")
            fresh[rank] = track

        with self._lock:
            self._players = fresh

        if fresh:
            self._on_network_update(fresh[1])

    def _poll_mixer_session(self):
        mixer_session = self._db.get_latest_mixer_session()
        if not mixer_session:
            return

        signature = tuple(sorted((str(k), repr(v)) for k, v in mixer_session.items()))
        if signature != self._last_mixer_signature:
            self._last_mixer_signature = signature
            logger.info("Mixer session probe: %s", mixer_session)

        is_active = self._infer_recording_active(mixer_session)
        if is_active is None:
            return
        if self._recording_active is None:
            self._recording_active = is_active
            return
        if is_active == self._recording_active:
            return

        self._recording_active = is_active
        if is_active:
            self._on_recording_started(mixer_session)
        else:
            self._on_recording_stopped(mixer_session)

    @staticmethod
    def _infer_recording_active(mixer_session: dict) -> Optional[bool]:
        fields = {str(key).lower(): value for key, value in mixer_session.items()}

        for key in (
            "endtime",
            "end_time",
            "stoptime",
            "stop_time",
            "finishtime",
            "finish_time",
            "endedat",
            "ended_at",
        ):
            if key in fields:
                return fields[key] in (None, "")

        for key in ("isrecording", "recording", "isactive", "active"):
            if key in fields:
                value = fields[key]
                if isinstance(value, bool):
                    return value
                if isinstance(value, (int, float)):
                    return bool(value)
                normalized = str(value).strip().lower()
                if normalized in {
                    "1",
                    "true",
                    "yes",
                    "on",
                    "active",
                    "recording",
                    "started",
                    "running",
                }:
                    return True
                if normalized in {
                    "0",
                    "false",
                    "no",
                    "off",
                    "inactive",
                    "stopped",
                    "ended",
                    "finished",
                }:
                    return False

        for key in ("status", "state", "recordstatus", "sessionstatus"):
            if key in fields:
                normalized = str(fields[key]).strip().lower()
                if normalized in {"active", "recording", "started", "running"}:
                    return True
                if normalized in {"inactive", "stopped", "ended", "finished"}:
                    return False

        return None

    # ------------------------------------------------------------------
    # Internal callback
    # ------------------------------------------------------------------

    def _on_network_update(self, track: TrackInfo):
        """Called by the listener when the most-recent track changes."""
        pnum = track.history_rank or 1

        with self._lock:
            prev_state = self._prev_states.get(pnum)
            is_new_track = bool(
                track.track_id and track.track_id != self._prev_ids.get(pnum)
            )

            if is_new_track:
                enriched = self._db.get_track_by_id(track.track_id)
                if enriched:
                    for name in (
                        "history_rank",
                        "source_deck",
                        "last_played_at",
                        "state",
                        "bpm",
                        "pitch",
                        "is_master",
                        "is_on_air",
                        "position_ms",
                    ):
                        setattr(enriched, name, getattr(track, name))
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
