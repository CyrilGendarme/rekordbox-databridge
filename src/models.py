from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Optional
from enum import Enum


class TrackState(Enum):
    LOADED   = "loaded"
    PLAYING  = "playing"
    PAUSED   = "paused"
    CUED     = "cued"
    EMPTY    = "empty"


@dataclass
class TrackInfo:
    """Represents a track loaded on a CDJ/XDJ deck."""

    # --- Identity ---
    track_id:      Optional[int]    = None
    title:         Optional[str]    = None
    artist:        Optional[str]    = None
    album:         Optional[str]    = None
    genre:         Optional[str]    = None
    label:         Optional[str]    = None
    comment:       Optional[str]    = None

    # --- File ---
    file_path:      Optional[str]    = None
    duration_ms:    Optional[int]    = None

    # --- Playback history ---
    last_played_at: Optional[str]    = None   # created_at from djmdSongHistory
    history_rank: Optional[int] = None  # 1 = most recent history entry
    source_deck: Optional[int] = None  # physical deck number if available

    # --- Musical ---
    bpm:           Optional[float]  = None
    key:           Optional[str]    = None
    rating:        Optional[int]    = None

    # --- Playback state ---
    state:         TrackState       = TrackState.EMPTY
    position_ms:   Optional[int]    = None
    pitch:         Optional[float]  = None   # % deviation
    is_master:     bool             = False
    is_on_air:     bool             = False

    # --- Cue points ---
    cue_points:    list             = field(default_factory=list)

    def __str__(self) -> str:
        if self.source_deck is not None:
            origin = f"Deck {self.source_deck}"
        elif self.history_rank is not None:
            origin = f"History #{self.history_rank}"
        else:
            origin = "Track"
        return (
            f"[{origin}] "
            f"{self.title or 'Unknown'} — {self.artist or 'Unknown'} "
            f"| {self.state.value.upper()} "
            f"| BPM: {self.bpm or '?'}"
        )


def parse_history_datetime(raw: Optional[str]) -> Optional[datetime]:
    """Parse Rekordbox history timestamp (YYYY-MM-DD HH:MM:SS)."""
    if not raw:
        return None
    try:
        return datetime.strptime(str(raw)[:19], "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return None


def history_utc_to_local_datetime(raw: Optional[str]) -> Optional[datetime]:
    """Interpret Rekordbox history timestamp as UTC and convert to local time."""
    parsed = parse_history_datetime(raw)
    if parsed is None:
        return None
    return parsed.replace(tzinfo=timezone.utc).astimezone()


def history_utc_to_local_sql(raw: Optional[str]) -> Optional[str]:
    """Convert a Rekordbox UTC timestamp to local SQL datetime string."""
    local_dt = history_utc_to_local_datetime(raw)
    if local_dt is None:
        return None
    return local_dt.strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class Session:
    """Represents a listening session with a playback-history cutoff."""

    started_at: datetime
    on_session_end: Optional[Callable[["Session", list[TrackInfo]], None]] = None
    ended_at: Optional[datetime] = None

    def __post_init__(self):
        # If started_at is naive, interpret it as local time.
        if self.started_at.tzinfo is None:
            self.started_at = self.started_at.astimezone()

    @classmethod
    def now(
        cls,
        on_session_end: Optional[Callable[["Session", list[TrackInfo]], None]] = None,
    ) -> "Session":
        return cls(started_at=datetime.now(), on_session_end=on_session_end)

    def since_sql(self) -> str:
        """Session cutoff as local SQL datetime string (for logs/display)."""
        return self.started_at.strftime("%Y-%m-%d %H:%M:%S")

    def since_sql_for_db(self) -> str:
        """Session cutoff as UTC SQL datetime string for DB created_at comparisons."""
        return self.started_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    def allows(self, played_at: Optional[str]) -> bool:
        """True when played_at (stored as UTC) is at/after local session start."""
        played_dt = history_utc_to_local_datetime(played_at)
        if played_dt is None:
            return True
        return played_dt >= self.started_at

    def end(self, played_tracks: list[TrackInfo]) -> None:
        """Mark session as ended and invoke optional end callback."""
        self.ended_at = datetime.now().astimezone()
        if self.on_session_end:
            self.on_session_end(self, played_tracks)
