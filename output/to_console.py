"""
Rekordbox DataBridge — CLI entry point.
Run with:  python main.py
"""

import logging
import os

from rich.table import Table

from src.rekordbox_data_pooling.models import TrackInfo

from src.orchestrator import Orchestrator

_LOG_LEVEL = getattr(
    logging, os.environ.get("PRODJ_LOG_LEVEL", "ERROR").upper(), logging.DEBUG
)
logging.basicConfig(
    level=_LOG_LEVEL,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


def _fmt_duration(seconds) -> str:
    """Convert seconds → m:ss string."""
    if not seconds:
        return "—"
    try:
        s = int(seconds)
        return f"{s // 60}:{s % 60:02d}"
    except (TypeError, ValueError):
        return "—"


def _stars(rating) -> str:
    """Convert 0-5 integer rating to unicode stars."""
    if not rating:
        return ""
    try:
        n = int(rating)
        return "★" * n + "☆" * max(0, 5 - n)
    except (TypeError, ValueError):
        return ""


def _fmt_played_at(raw: str | None) -> str:
    """Format a DB datetime string (YYYY-MM-DD HH:MM:SS) for display."""
    if not raw:
        return "—"
    try:
        from datetime import datetime as _dt

        dt = _dt.strptime(raw[:19], "%Y-%m-%d %H:%M:%S")
        today = _dt.now().date()
        if dt.date() == today:
            return dt.strftime("%H:%M:%S")
        return dt.strftime("%d/%m  %H:%M")
    except (ValueError, TypeError):
        return str(raw)[:16]


def build_console_table(event) -> Table:
    title = f"🎛  Rekordbox DataBridge"
    table = Table(title=title, expand=True)
    table.add_column("#", style="bold", width=3)
    table.add_column("Title", style="bold white", min_width=20)
    table.add_column("Artist", style="cyan", min_width=16)
    table.add_column("Album", style="blue", min_width=14)
    table.add_column("Genre", style="magenta", min_width=10)
    table.add_column("Label", style="yellow", min_width=10)
    table.add_column("BPM", width=6)
    table.add_column("Key", width=5)
    table.add_column("Dur", width=6)
    table.add_column("Last Played", width=12)
    table.add_column("Rating", width=7)
    table.add_column("Comment", style="dim", min_width=14)

    orchestrator = Orchestrator()

    players = orchestrator.get_last_20_tracks()

    if not players:
        table.add_row(*["—"] * 12)
        return table

    for rank, p in enumerate(players, start=1):
        t: TrackInfo = p["track"]
        table.add_row(
            str(rank),
            t.title or "—",
            t.artist or "—",
            t.album or "—",
            t.genre or "—",
            t.label or "—",
            f"{t.bpm:.1f}" if t.bpm else "—",
            t.key or "—",
            _fmt_duration(t.duration_ms),
            _fmt_played_at(t.last_played_at),
            _stars(t.rating),
            t.comment or "",
        )
    return table
