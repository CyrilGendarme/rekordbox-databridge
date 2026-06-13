"""
Rekordbox DataBridge — CLI entry point.
Run with:  python main.py
"""

import logging
import os
import signal
import sys
import threading
import time
from datetime import datetime

from rich.console import Console
from rich.live import Live
from rich.table import Table

from src import RekordboxBridge
from src.rekordbox_data_pooling.models import Session
from src.session_handlers import save_session_to_files
from src.rekordbox_data_pooling.models import TrackInfo
from src.virtual_midi_listener.listener import listen_channel_faders
from src.rekordbox_capture_ocr.rekordbox_process import rekordbox_startup_sequence

_LOG_LEVEL = getattr(
    logging, os.environ.get("PRODJ_LOG_LEVEL", "ERROR").upper(), logging.DEBUG
)
logging.basicConfig(
    level=_LOG_LEVEL,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

console = Console()

from src.virtual_midi_listener.state import MixerStateMirror

mirror = MixerStateMirror()


# ── Helpers ───────────────────────────────────────────────────────────────────


_last_updated: str = "—"
_last_watermark: int = -1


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


def build_table(bridge: RekordboxBridge) -> Table:
    global _last_updated, _last_watermark
    title = (
        f"🎛  Rekordbox DataBridge"
        f"  [dim]│  updated {_last_updated}  │  watermark {_last_watermark}[/]"
    )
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

    players = bridge.active_players
    if not players:
        table.add_row(*["—"] * 12)
        return table

    for rank in sorted(players):
        t: TrackInfo = players[rank]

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


# ── Main ──────────────────────────────────────────────────────────────────────


def _on_loaded(t: TrackInfo):
    global _last_updated, _last_watermark
    _last_updated = datetime.now().strftime("%H:%M:%S")
    _last_watermark = getattr(t, "_watermark", _last_watermark)
    parts = [
        f"[bold white]{t.title or '?'}[/]",
        f"[cyan]{t.artist or '?'}[/]",
    ]
    if t.album:
        parts.append(f"album: [blue]{t.album}[/]")
    if t.genre:
        parts.append(f"genre: [magenta]{t.genre}[/]")
    if t.label:
        parts.append(f"label: [yellow]{t.label}[/]")
    if t.bpm:
        parts.append(f"BPM: {t.bpm:.1f}")
    if t.key:
        parts.append(f"key: {t.key}")
    if t.duration_ms:
        parts.append(f"dur: {_fmt_duration(t.duration_ms)}")
    if t.last_played_at:
        parts.append(f"played: [green]{_fmt_played_at(t.last_played_at)}[/]")
    if t.rating:
        parts.append(_stars(t.rating))
    if t.comment:
        parts.append(f"[dim]{t.comment}[/]")
    console.log("[green]▶ NEW TRACK[/]  " + "  |  ".join(parts))


def _set_background_thread_priority() -> None:
    """Best-effort background scheduling for non-latency-sensitive workers."""
    try:
        if os.name == "nt":
            import ctypes

            kernel32 = ctypes.windll.kernel32
            current_thread = kernel32.GetCurrentThread()
            # THREAD_MODE_BACKGROUND_BEGIN
            kernel32.SetThreadPriority(current_thread, 0x00010000)
        elif hasattr(os, "nice"):
            os.nice(10)
    except Exception:
        pass


def _start_periodic_worker_thread(
    *,
    name: str,
    every_seconds: float,
    fn,
) -> threading.Thread:
    def _runner() -> None:
        _set_background_thread_priority()
        while True:
            started = time.monotonic()
            try:
                fn()
            except Exception as exc:
                console.log(f"[yellow]{name} worker error:[/] {exc}")

            elapsed = time.monotonic() - started
            time.sleep(max(0.0, every_seconds - elapsed))

    thread = threading.Thread(
        target=_runner,
        name=name,
        daemon=True,
    )
    thread.start()
    return thread


def _start_rekordbox_ocr_threads() -> list[threading.Thread]:
    try:
        from src.rekordbox_capture_ocr.state import RerkordboxAppState
    except Exception as exc:
        console.log(f"[yellow]OCR workers disabled:[/] {exc}")
        return []

    app_state = RerkordboxAppState()
    return [
        _start_periodic_worker_thread(
            name="rekordbox-panels-state",
            every_seconds=5.0,
            fn=app_state.update_rekordbox_panels_state,
        ),
        _start_periodic_worker_thread(
            name="rekordbox-track-names",
            every_seconds=2.0,
            fn=app_state.detect_all_loaded_track_names,
        ),
    ]


def rekordbox_startup_seq_and_launch_threads() -> list[threading.Thread]:
    """
    Run the Rekordbox startup sequence and launch background threads for
    OCR detection of track names and panel states.
    """
    from src.rekordbox_capture_ocr.state import RerkordboxAppState

    rerkordbox_app_state = RerkordboxAppState()

    # Run the Rekordbox startup sequence
    rekordbox_startup_sequence()

    # Launch background threads for OCR detection and panel state updates
    _start_periodic_worker_thread(
        name="virtual-midi-listener",
        every_seconds=1.0,
        fn=listen_channel_faders,
    )
    _start_rekordbox_ocr_threads()


def main():
    global _last_updated, _last_watermark
    console.print("[bold magenta]Rekordbox DataBridge[/] starting…\n")

    use_session = os.environ.get("PRODJ_USE_SESSION", "0").lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    session = Session.now(on_session_end=save_session_to_files) if use_session else None
    if use_session:
        console.log(f"[yellow]Session enabled[/] from {session.since_sql()}")
    else:
        console.log("[dim]Session disabled[/] (showing recent history without cutoff)")

    rekordbox_startup_seq_and_launch_threads()

    bridge = RekordboxBridge(session=session)
    bridge.on_track_loaded = _on_loaded
    bridge.on_track_playing = lambda t: console.log(f"[bold green]PLAYING[/] {t}")
    bridge.on_master_change = lambda t: console.log(f"[yellow]MASTER →[/] {t}")
    bridge.on_recording_started = lambda s: console.log("foo: recording started")
    bridge.on_recording_stopped = lambda s: console.log("foo: recording stopped")

    def _shutdown(sig, frame):
        console.print("\n[red]Shutting down…[/]")
        bridge.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    with bridge:
        # Also update the timestamp/watermark each poll cycle so the
        # footer stays fresh even when no track changes.
        _orig_poll = bridge._pdj._poll_once

        def _patched_poll():
            global _last_watermark
            _orig_poll()
            _last_watermark = bridge._pdj._last_watermark

        bridge._pdj._poll_once = _patched_poll

        with Live(build_table(bridge), refresh_per_second=4, console=console) as live:
            while True:
                live.update(build_table(bridge))
                time.sleep(0.5)


if __name__ == "__main__":
    main()
