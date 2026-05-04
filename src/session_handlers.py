"""
Session event handlers and example use-case actions.

These are concrete implementations of session callbacks (on_session_end, etc.)
suitable for use as-is or as starting points for custom integrations.
"""

from pathlib import Path

from .models import Session, TrackInfo


def save_session_to_txt(
    session: Session,
    played_tracks: list[TrackInfo],
    output_dir: str = "output/session_logs",
) -> None:
    """Dev helper: save session datetime and played tracks in a configurable folder."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    started = session.started_at.strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"session_{started}.txt"
    ended = session.ended_at.strftime("%Y-%m-%d %H:%M:%S") if session.ended_at else ""

    lines = [
        "Rekordbox DataBridge Session",
        f"started_at: {session.since_sql()}",
        f"ended_at:   {ended}",
        f"tracks:     {len(played_tracks)}",
        "",
    ]

    for idx, t in enumerate(played_tracks, start=1):
        lines.append(
            f"{idx:03d}. id={t.track_id or '?'} title={t.title or '?'} artist={t.artist or '?'} "
            f"deck={t.source_deck if t.source_deck is not None else '?'} "
            f"played_at={t.last_played_at or '?'}"
        )

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
