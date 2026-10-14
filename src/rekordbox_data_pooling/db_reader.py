"""
Reads track metadata directly from Rekordbox's local SQLite database.

Rekordbox 6+ uses SQLCipher to encrypt master.db.  We open it with the
well-known community-derived key via the ``sqlcipher3`` DBAPI2 driver.

Default locations:
  Windows : %APPDATA%\\Pioneer\\rekordbox\\master.db
  macOS   : ~/Library/Application Support/Pioneer/rekordbox/master.db
"""

import os
import platform
import logging
from pathlib import Path
from typing import Optional

try:
    from sqlcipher3 import dbapi2 as _sqlcipher  # type: ignore
except ImportError:  # pragma: no cover
    import sqlite3 as _sqlcipher  # type: ignore  # fallback for tests / unencrypted DBs

from .models import TrackInfo

logger = logging.getLogger(__name__)

# Rekordbox 6 SQLCipher key (community-derived, widely documented).
_REKORDBOX_KEY = "402fd482c38817c35ffa8ffb8c7d93143b749e7d315df7a81732a1ff43608497"


def _default_db_path() -> Path:
    system = platform.system()
    if system == "Windows":
        base = Path(os.environ.get("APPDATA", "~")).expanduser()
        return base / "Pioneer" / "rekordbox" / "master.db"
    elif system == "Darwin":  # macOS
        return Path.home() / "Library" / "Application Support" / "Pioneer" / "rekordbox" / "master.db"
    else:  # Linux (rare but possible via Wine)
        return Path.home() / ".wine" / "drive_c" / "users" / os.getlogin() / "AppData" / "Roaming" / "Pioneer" / "rekordbox" / "master.db"


class RekordboxDBReader:
    """
    Read-only access to the Rekordbox local library database (SQLCipher-encrypted).
    Safe to use while Rekordbox is running — only issues read-only queries.
    """

    # ── Track metadata ─────────────────────────────────────────────────
    # Real column names in Rekordbox 6 master.db:
    #   Length   (INTEGER, seconds)    ← was TotalTime in older schemas
    #   Commnt   (VARCHAR)             ← misspelled by Pioneer, not "Comment"
    #   KeyID    (FK → djmdKey.ID)     ← replaces inline Tonality column
    TRACK_QUERY = """
        SELECT
            c.ID,
            c.Title,
            a.Name  AS Artist,
            al.Name AS Album,
            g.Name  AS Genre,
            lb.Name AS Label,
            c.Commnt    AS Comment,
            c.FolderPath,
            c.Length    AS TotalTime,
            c.BPM,
            k.ScaleName AS Tonality,
            c.Rating
        FROM  djmdContent   c
        LEFT JOIN djmdArtist  a  ON a.ID  = c.ArtistID
        LEFT JOIN djmdAlbum   al ON al.ID = c.AlbumID
        LEFT JOIN djmdGenre   g  ON g.ID  = c.GenreID
        LEFT JOIN djmdLabel   lb ON lb.ID = c.LabelID
        LEFT JOIN djmdKey     k  ON k.ID  = c.KeyID
        WHERE c.ID = ?
    """

    COLLECTION_QUERY = """
        SELECT
            c.ID,
            c.Title,
            a.Name  AS Artist,
            al.Name AS Album,
            g.Name  AS Genre,
            lb.Name AS Label,
            c.Commnt    AS Comment,
            c.FolderPath,
            c.Length    AS TotalTime,
            c.BPM,
            k.ScaleName AS Tonality,
            c.Rating,
            c.DJPlayCount AS PlayCount
        FROM  djmdContent   c
        LEFT JOIN djmdArtist  a  ON a.ID  = c.ArtistID
        LEFT JOIN djmdAlbum   al ON al.ID = c.AlbumID
        LEFT JOIN djmdGenre   g  ON g.ID  = c.GenreID
        LEFT JOIN djmdLabel   lb ON lb.ID = c.LabelID
        LEFT JOIN djmdKey     k  ON k.ID  = c.KeyID
        ORDER BY c.Title COLLATE NOCASE
    """

    CUE_QUERY = """
        SELECT InMsec, Color, Kind
        FROM   djmdCue
        WHERE  ContentID = ?
        ORDER  BY InMsec
    """

    # ── Watermark: detect any new djmdSongHistory row ─────────────────
    # We use MAX(created_at) rather than MAX(rb_local_usn) because
    # rb_local_usn is a DB-wide counter that can advance from metadata
    # edits or library syncs — not just plays.  created_at only moves
    # when a real new play row is inserted into djmdSongHistory.
    WATERMARK_QUERY = """
        SELECT COALESCE(MAX(created_at), '') AS max_usn
        FROM   djmdSongHistory
    """

    # ── Most-recent unique tracks for display ─────────────────────────
    # Simple DISTINCT-like approach: one row per ContentID, ordered by
    # the highest rb_local_usn that ContentID ever reached.
    HISTORY_QUERY = """
        SELECT   ContentID,
                 MAX(created_at)  AS StartTime,
                 NULL             AS PlayTime
        FROM     djmdSongHistory
        GROUP BY ContentID
        ORDER BY MAX(created_at) DESC
        LIMIT    ?
    """

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = Path(db_path) if db_path else _default_db_path()
        self._conn = None
        self._history_deck_col: Optional[str] = None
        self._history_deck_col_checked = False
        logger.info("DB path: %s", self.db_path)

    # ------------------------------------------------------------------
    # Connection helpers
    # ------------------------------------------------------------------

    def connect(self) -> bool:
        """Open the SQLCipher-encrypted Rekordbox database for reading."""
        if not self.db_path.exists():
            logger.warning("Database not found at %s", self.db_path)
            return False
        try:
            conn = _sqlcipher.connect(str(self.db_path))
            conn.execute(f"PRAGMA key='{_REKORDBOX_KEY}'")
            conn.row_factory = _sqlcipher.Row
            # Validate: if key is wrong or file is corrupt this will raise
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
            self._conn = conn
            logger.debug("Connected to Rekordbox DB")
            self._log_db_snapshot()
            return True
        except Exception as exc:
            logger.error("Cannot open DB: %s", exc)
            self._conn = None
            return False

    def _log_db_snapshot(self):
        """Dump every table's row-count and first 5 rows at DEBUG level."""
        if not self._conn:
            return
        try:
            tables = [
                r[0] for r in self._conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                ).fetchall()
            ]
            logger.debug("=== DB SNAPSHOT: %d tables: %s ===", len(tables), tables)
            for tbl in tables:
                try:
                    count = self._conn.execute(
                        f"SELECT COUNT(*) FROM [{tbl}]"
                    ).fetchone()[0]
                    rows = self._conn.execute(
                        f"SELECT * FROM [{tbl}] LIMIT 5"
                    ).fetchall()
                    logger.debug("  [%s] %d rows", tbl, count)
                    for row in rows:
                        logger.debug("    %s", dict(row))
                except Exception as exc:
                    logger.debug("  [%s] unreadable: %s", tbl, exc)
        except Exception as exc:
            logger.debug("_log_db_snapshot failed: %s", exc)

    def disconnect(self):
        if self._conn:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *_):
        self.disconnect()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_track_by_id(self, track_id: int) -> Optional[TrackInfo]:
        """Fetch full track metadata from the library by rekordbox track ID."""
        if not self._conn:
            logger.error("Not connected — call connect() first.")
            return None

        row = self._conn.execute(self.TRACK_QUERY, (track_id,)).fetchone()
        if not row:
            logger.warning("Track ID %s not found in DB.", track_id)
            return None

        cue_rows = self._conn.execute(self.CUE_QUERY, (track_id,)).fetchall()
        cue_points = [
            {"position_ms": r["InMsec"], "color": r["Color"], "kind": r["Kind"]}
            for r in cue_rows
        ]

        return TrackInfo(
            track_id=track_id,
            title=row["Title"],
            artist=row["Artist"],
            album=row["Album"],
            genre=row["Genre"],
            label=row["Label"],
            comment=row["Comment"],
            file_path=row["FolderPath"],
            duration_ms=row["TotalTime"],
            bpm=row["BPM"] / 100.0 if row["BPM"] else None,  # stored as int×100
            key=row["Tonality"],
            rating=row["Rating"],
            cue_points=cue_points,
        )

    def get_history_watermark(self) -> str:
        """
        Return the current MAX(created_at) from djmdSongHistory as a string.
        Advances whenever Rekordbox records a new play row.
        Returns '' if the table is empty or on error.
        """
        if not self._conn:
            return ""
        try:
            row = self._conn.execute(self.WATERMARK_QUERY).fetchone()
            val = str(row["max_usn"]) if row else ""
            logger.debug("history watermark: %s", val)
            return val
        except Exception as exc:
            logger.debug("get_history_watermark failed: %s", exc)
            return ""

    def get_recent_history(
        self, limit: int = 4, since_time: Optional[str] = None
    ) -> list[dict]:
        """
        Return the most recently played unique tracks from djmdSongHistory.
        Deduplicates by ContentID (keeps latest occurrence per track).
        If since_time is provided, only includes rows with created_at >= since_time.
        Returns a list of dicts: {content_id, start_time, play_time}.
        Returns [] when the history table is empty — does NOT fall back to
        djmdContent (that table orders by metadata-edit time, not playback).
        """
        if not self._conn:
            return []
        try:
            deck_col = self._detect_history_deck_column()
            deck_select = (
                f", MAX({deck_col}) AS SourceDeck"
                if deck_col
                else ", NULL AS SourceDeck"
            )
            where_clause = "WHERE created_at >= ?" if since_time else ""
            query = f"""
                SELECT   ContentID,
                         MAX(created_at)  AS StartTime,
                         NULL             AS PlayTime
                         {deck_select}
                FROM     djmdSongHistory
                {where_clause}
                GROUP BY ContentID
                ORDER BY MAX(created_at) DESC
                LIMIT    ?
            """
            params = (since_time, limit) if since_time else (limit,)
            rows = self._conn.execute(query, params).fetchall()
            result = [
                {
                    "content_id": r["ContentID"],
                    "start_time": r["StartTime"],
                    "play_time": r["PlayTime"],
                }
                for r in rows
            ]
            logger.debug(
                "get_recent_history: %d rows — %s",
                len(result),
                [e["content_id"] for e in result],
            )
            return result
        except Exception as exc:
            logger.debug("get_recent_history failed: %s", exc)
            return []

    def get_latest_mixer_session(self) -> Optional[dict]:
        """Return the latest djmdMixerSession row for recording-state probing."""
        if not self._conn:
            return None
        try:
            row = self._conn.execute(
                "SELECT rowid AS probe_rowid, * FROM djmdMixerSession ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            return dict(row) if row else None
        except Exception as exc:
            logger.debug("get_latest_mixer_session failed: %s", exc)
            return None

    def _detect_history_deck_column(self) -> Optional[str]:
        """Return a djmdSongHistory column name that stores source deck, if available."""
        if not self._conn:
            return None
        if self._history_deck_col_checked:
            return self._history_deck_col

        self._history_deck_col_checked = True
        try:
            rows = self._conn.execute("PRAGMA table_info(djmdSongHistory)").fetchall()
            cols = {str(r["name"]).lower(): str(r["name"]) for r in rows}
            for candidate in (
                "playerno",
                "playerid",
                "playernum",
                "deckno",
                "deck_number",
                "deviceno",
                "device_number",
            ):
                if candidate in cols:
                    self._history_deck_col = cols[candidate]
                    logger.debug(
                        "Detected history source-deck column: %s",
                        self._history_deck_col,
                    )
                    break
        except Exception as exc:
            logger.debug("_detect_history_deck_column failed: %s", exc)

        return self._history_deck_col

    def get_all_tracks(self) -> list[TrackInfo]:
        """Load the whole collection (one query, no cue points)."""
        if not self._conn:
            return []
        rows = self._conn.execute(self.COLLECTION_QUERY).fetchall()
        return [
            TrackInfo(
                track_id=r["ID"],
                title=r["Title"],
                artist=r["Artist"],
                album=r["Album"],
                genre=r["Genre"],
                label=r["Label"],
                comment=r["Comment"],
                file_path=r["FolderPath"],
                duration_ms=r["TotalTime"],
                bpm=r["BPM"] / 100.0 if r["BPM"] else None,
                key=r["Tonality"],
                rating=r["Rating"],
                play_count=r["PlayCount"],
            )
            for r in rows
        ]

    def search_tracks(self, query: str, limit: int = 20) -> list[TrackInfo]:
        """Simple full-text search across title and artist."""
        if not self._conn:
            return []
        sql = """
            SELECT c.ID FROM djmdContent c
            LEFT JOIN djmdArtist a ON a.ID = c.ArtistID
            WHERE c.Title LIKE ? OR a.Name LIKE ?
            LIMIT ?
        """
        like = f"%{query}%"
        rows = self._conn.execute(sql, (like, like, limit)).fetchall()
        results = []
        for row in rows:
            track = self.get_track_by_id(row["ID"])
            if track:
                results.append(track)
        return results
