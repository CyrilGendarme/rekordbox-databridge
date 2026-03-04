from dataclasses import dataclass, field
from typing import Optional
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
    player_number: int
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
        return (
            f"[Player {self.player_number}] "
            f"{self.title or 'Unknown'} — {self.artist or 'Unknown'} "
            f"| {self.state.value.upper()} "
            f"| BPM: {self.bpm or '?'}"
        )