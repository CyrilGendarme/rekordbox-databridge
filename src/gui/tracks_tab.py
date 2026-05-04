import tkinter as tk
from tkinter import ttk
from tkinter import filedialog
from datetime import datetime
import os
import json
from pathlib import Path
from typing import Dict, List, Optional

from .widgets import InfoLabel, ScrollableFrame
from ..bridge import RekordboxBridge
from ..models import Session, TrackInfo
from ..session_handlers import save_session_to_txt


class TracksTab:
    """Tracks tab showing recently played tracks in a live in-app view."""

    def __init__(self, parent_frame: ttk.Frame):
        self.parent = parent_frame
        self._bridge: Optional[RekordboxBridge] = None
        self._running = False
        self._last_signature: tuple = ()
        self._cards: List[ttk.Frame] = []
        self._settings_path = Path("output") / "gui_settings.json"
        self._default_session_log_dir = "output/session_logs"
        self._session_log_dir_var = tk.StringVar(value=self._load_session_log_dir())

        self._create_widgets()
        self._start_live_view()
        self.parent.bind("<Destroy>", self._on_destroy, add="+")

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _create_widgets(self):
        container = ttk.Frame(self.parent)
        container.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        InfoLabel(
            container,
            text="Live recently played tracks (updates automatically).",
        ).pack(anchor="w", pady=(0, 10))

        controls = ttk.Frame(container)
        controls.pack(fill=tk.X, pady=(0, 10))

        self.action_btn = ttk.Button(
            controls,
            text="Start",
            style="Accent.TButton",
            command=self._toggle_live_view,
        )
        self.action_btn.pack(side=tk.LEFT, padx=(0, 8))

        ttk.Label(controls, text="Session logs:").pack(side=tk.LEFT, padx=(4, 6))
        self.session_log_dir_btn = ttk.Button(
            controls,
            text="Browse...",
            command=self._browse_session_log_dir,
        )
        self.session_log_dir_btn.pack(side=tk.LEFT, padx=(0, 8))

        self.session_log_dir_label = ttk.Label(
            controls,
            text=self._session_log_dir_var.get(),
            foreground="gray",
        )
        self.session_log_dir_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._session_log_dir_var.trace_add("write", self._on_session_log_dir_var_changed)

        self.scroll = ScrollableFrame(container)
        self.scroll.pack(fill=tk.BOTH, expand=True)
        self.cards_frame = self.scroll.get_frame()

        # Status
        self.status_label = ttk.Label(
            container, text="Not started", foreground="gray"
        )
        self.status_label.pack(anchor="w", pady=(5, 0))

    # ------------------------------------------------------------------
    # Public API (compat)
    # ------------------------------------------------------------------

    def set_tracks(self, tracks: List[TrackInfo]):
        """Compatibility method: accepts a list and renders it as static cards."""
        self._render_tracks({i: t for i, t in enumerate(tracks, start=1)})

    # ------------------------------------------------------------------
    # Live view
    # ------------------------------------------------------------------

    def _toggle_live_view(self):
        if self._running:
            self._stop_live_view()
        else:
            self._start_live_view()

    def _start_live_view(self):
        if self._running:
            return
        # A new start always begins with a clean view.
        self._clear_cards(reset_signature=True)

        # Start always uses a fresh bridge instance so session/time state is reset.
        if self._bridge is not None:
            try:
                self._bridge.stop()
            except Exception:
                pass

        use_session = os.environ.get("PRODJ_USE_SESSION", "0").lower() in {
            "1", "true", "yes", "on"
        }
        session_log_dir = self._get_session_log_dir()
        try:
            self._save_session_log_dir(session_log_dir)
        except OSError:
            self.status_label.config(text="Could not save GUI settings", foreground="orange")
        session = (
            Session.now(
                on_session_end=lambda s, tracks: save_session_to_txt(
                    s,
                    tracks,
                    session_log_dir,
                )
            )
            if use_session
            else None
        )
        self._bridge = RekordboxBridge(session=session)

        self._bridge.start()
        self._running = True
        self.status_label.config(text="Live view running", foreground="green")
        self.action_btn.config(text="Stop")
        self._refresh_from_bridge()

    def _stop_live_view(self):
        if self._bridge and self._running:
            self._bridge.stop()
        self._running = False
        self.status_label.config(text="Live view stopped", foreground="gray")
        self.action_btn.config(text="Start")

    def _refresh_from_bridge(self):
        if not self._running or not self._bridge:
            return

        players = self._bridge.active_players
        signature = tuple(
            (
                rank,
                t.track_id,
                t.state.value,
                t.bpm,
                t.source_deck,
                t.last_played_at,
            )
            for rank, t in sorted(players.items())
        )

        if signature != self._last_signature:
            self._last_signature = signature
            self._render_tracks(players)

        self.parent.after(400, self._refresh_from_bridge)

    def _render_tracks(self, players: Dict[int, TrackInfo]):
        self._clear_cards(reset_signature=False)

        if not players:
            ttk.Label(self.cards_frame, text="No tracks played yet.", style="Dim.TLabel").pack(
                anchor="w", padx=8, pady=8
            )
            self.status_label.config(
                text=f"Waiting for history updates... {datetime.now().strftime('%H:%M:%S')}",
                foreground="gray",
            )
            return

        for rank, track in sorted(players.items()):
            card = ttk.Frame(self.cards_frame, style="Card.TFrame", padding=10)
            card.pack(fill=tk.X, padx=6, pady=5)
            self._cards.append(card)

            title = track.title or "Unknown"
            artist = track.artist or "Unknown"
            ttk.Label(
                card,
                text=f"#{rank}  {title} — {artist}",
                style="Title.TLabel",
            ).pack(anchor="w")

            album = track.album or "?"
            genre = track.genre or "?"
            label = track.label or "?"
            bpm = f"{track.bpm:.1f}" if track.bpm else "?"
            deck = str(track.source_deck) if track.source_deck is not None else "?"
            played = self._fmt_played_at(track.last_played_at)

            ttk.Label(
                card,
                text=(
                    f"state {track.state.value.upper()}  |  BPM {bpm}  |  deck {deck}  |  "
                    f"album {album}  |  genre {genre}  |  label {label}"
                ),
                style="Mono.TLabel",
            ).pack(anchor="w", pady=(4, 0))

            ttk.Label(
                card,
                text=f"last played {played}",
                style="Dim.TLabel",
            ).pack(anchor="w", pady=(2, 0))

        self.status_label.config(
            text=f"Showing {len(players)} recent tracks — {datetime.now().strftime('%H:%M:%S')}",
            foreground="green",
        )

    def _clear_cards(self, reset_signature: bool = True):
        for child in self.cards_frame.winfo_children():
            child.destroy()
        self._cards.clear()
        if reset_signature:
            self._last_signature = ()

    def _fmt_played_at(self, raw: Optional[str]) -> str:
        if not raw:
            return "?"
        try:
            dt = datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S")
            return dt.strftime("%H:%M:%S")
        except (ValueError, TypeError):
            return str(raw)

    def _on_destroy(self, event=None):
        if event is not None and event.widget is not self.parent:
            return
        self._stop_live_view()


    def _get_session_log_dir(self) -> str:
        value = self._session_log_dir_var.get().strip()
        if not value:
            value = self._default_session_log_dir
            self._session_log_dir_var.set(value)
        return value

    def _load_session_log_dir(self) -> str:
        env_default = os.environ.get("PRODJ_SESSION_LOG_DIR", self._default_session_log_dir)
        try:
            if not self._settings_path.exists():
                return env_default
            data = json.loads(self._settings_path.read_text(encoding="utf-8"))
            value = str(data.get("session_log_dir", "")).strip()
            return value or env_default
        except (OSError, ValueError, TypeError):
            return env_default

    def _save_session_log_dir(self, value: str) -> None:
        self._settings_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"session_log_dir": value}
        self._settings_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=True) + "\n",
            encoding="utf-8",
        )

    def _browse_session_log_dir(self):
        current = self._session_log_dir_var.get()
        selected = filedialog.askdirectory(
            title="Select Session Log Directory",
            initialdir=current or self._default_session_log_dir,
        )
        if selected:
            self._session_log_dir_var.set(selected)
            try:
                self._save_session_log_dir(selected)
            except OSError:
                self.status_label.config(text="Could not save GUI settings", foreground="orange")

    def _on_session_log_dir_var_changed(self, *args):
        self.session_log_dir_label.config(text=self._session_log_dir_var.get())
