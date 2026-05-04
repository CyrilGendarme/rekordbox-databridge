"""
Rekordbox recently-played track listener — DB polling mode.

Polls Rekordbox's master.db for the most recently played tracks using
RekordboxDBReader.get_recent_history(), then fires on_track_update
whenever the list changes.

No network sockets. No deck state. No Administrator privileges.
"""

from __future__ import annotations

import logging
import threading
from typing import Callable, Dict, List, Optional

from .models import Session, TrackInfo, TrackState, history_utc_to_local_sql

logger = logging.getLogger(__name__)

POLL_INTERVAL = 1.0   # seconds between DB polls


class ProDJLinkListener:
    """
    Polls Rekordbox's master.db for recently played tracks.

    Fires on_track_update whenever the history list changes.
    The _players dict maps a 1-based rank to the TrackInfo
    (rank 1 = most recently played).
    """

    def __init__(
        self,
        on_track_update: Optional[Callable[[TrackInfo], None]] = None,
        db_reader=None,
        session: Optional[Session] = None,
    ):
        self._players: Dict[int, TrackInfo] = {}
        self._lock       = threading.Lock()
        self.db_only     = True

        self.on_track_update: Optional[Callable[[TrackInfo], None]] = on_track_update
        self.on_player_gone:  Optional[Callable[[int], None]]       = None

        self._db_reader  = db_reader
        self.session = session
        self._stop_event = threading.Event()
        self._thread:    Optional[threading.Thread] = None

        # Watermark: MAX(created_at) from djmdSongHistory at last poll.
        # Advances whenever Rekordbox records a new play row.
        # More reliable than rb_local_usn which also advances on metadata edits.
        self._last_watermark: str = ""

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self):
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._poll_loop, name="pdj-history-poll", daemon=True
        )
        self._thread.start()
        logger.info(
            "ProDJLinkListener started — history polling every %.1fs.", POLL_INTERVAL
        )

    def stop(self):
        self._stop_event.set()
        logger.info("ProDJLinkListener stopped.")

    @property
    def active_players(self) -> Dict[int, TrackInfo]:
        """Return a snapshot of the recent-history map (rank → TrackInfo)."""
        with self._lock:
            return dict(self._players)

    # ------------------------------------------------------------------
    # Poll loop
    # ------------------------------------------------------------------

    def _poll_loop(self):
        while not self._stop_event.is_set():
            try:
                self._poll_once()
            except Exception as exc:
                logger.debug("Poll error: %s", exc)
            self._stop_event.wait(POLL_INTERVAL)

    def _poll_once(self):
        if not self._db_reader:
            return

        # Reconnect each poll: Rekordbox writes via WAL and our handle
        # may be stale if we hold it open across writes.
        self._db_reader.disconnect()
        if not self._db_reader.connect():
            logger.warning("_poll_once: could not connect to DB")
            return

        since_time = self.session.since_sql_for_db() if self.session else None
        history = self._db_reader.get_recent_history(limit=4, since_time=since_time)
        logger.info(
            "History fetch: rows=%d since=%s",
            len(history),
            since_time or "<none>",
        )
        if self.session:
            filtered: List[dict] = []
            for entry in history:
                start_time_utc = entry.get("start_time")
                start_time_local = history_utc_to_local_sql(start_time_utc)
                allowed = self.session.allows(start_time_utc)
                logger.info(
                    "Session compare: start_utc=%s start_local=%s >= session_local=%s ? %s (content_id=%s)",
                    start_time_utc,
                    start_time_local,
                    self.session.since_sql(),
                    allowed,
                    entry.get("content_id"),
                )
                if allowed:
                    filtered.append(entry)
            history = filtered
            logger.info("History after session filter: rows=%d", len(history))
        watermark = self._db_reader.get_history_watermark()
        logger.debug("_poll_once: watermark=%d  last=%d  history=%s",
                     watermark, self._last_watermark,
                     [e["content_id"] for e in history])

        if not history:
            logger.debug("_poll_once: empty history — nothing to display")
            return

        if watermark <= self._last_watermark:
            logger.debug("_poll_once: watermark unchanged — skipping")
            return

        logger.debug("_poll_once: watermark advanced %d -> %d",
                     self._last_watermark, watermark)
        self._last_watermark = watermark

        fresh: Dict[int, TrackInfo] = {}
        for rank, entry in enumerate(history, start=1):
            content_id = entry["content_id"]
            if not content_id:
                logger.debug("_poll_once: rank %d has no content_id — skip", rank)
                continue
            track = self._db_reader.get_track_by_id(content_id)
            if track is None:
                logger.debug("_poll_once: get_track_by_id(%s) returned None — skip", content_id)
                continue
            track.history_rank   = rank
            track.source_deck    = entry.get("source_deck")
            track.state          = TrackState.LOADED
            track.last_played_at = history_utc_to_local_sql(entry.get("start_time")) or entry.get("start_time")
            fresh[rank] = track
            logger.info(
                "Loaded track rank=%d content_id=%s title=%s deck=%s played_at=%s",
                rank,
                track.track_id,
                track.title,
                track.source_deck,
                track.last_played_at,
            )
            logger.debug("_poll_once: rank %d => %s / %s", rank, track.title, track.artist)

        with self._lock:
            self._players = fresh

        # Fire callback for rank-1 (most recent) when it changes
        if fresh and self.on_track_update:
            self.on_track_update(fresh[1])
