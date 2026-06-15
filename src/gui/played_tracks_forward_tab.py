import tkinter as tk
from tkinter import ttk
from tkinter import filedialog
from datetime import datetime
import os
import json
from pathlib import Path
from typing import List

from rich.console import Console

from .widgets import InfoLabel, ScrollableFrame
from ..rekordbox_data_pooling.models import Session, TrackInfo
from ..session_handlers import save_session_to_files
from output.to_ssh_event_push import Forwarder
from src.orchestrator import Orchestrator
from output.to_console import build_console_table

console = Console()
orchestrator = Orchestrator()
forwarder = Forwarder()


class PlayedTracksForwardTab:
    """Tracks tab showing recently played tracks in a live in-app view."""

    def __init__(self, parent_frame: ttk.Frame):
        self.parent = parent_frame
        self._running = False
        self._cards: List[ttk.Frame] = []
        self._settings_path = Path("output") / "gui_settings.json"
        self._tracks: List[TrackInfo] = []
        self._session = None

        settings = self._load_settings()
        # Keep backward compatibility with older GUI setting key: to_log_file.
        self._to_session_files_var = tk.BooleanVar(
            value=bool(settings.get("to_log_file", False))
        )
        self._to_table_var = tk.BooleanVar(value=bool(settings.get("to_table", True)))
        self._to_ssh_push_var = tk.BooleanVar(
            value=bool(settings.get("to_ssh_push", False))
        )
        self._to_console_var = tk.BooleanVar(
            value=bool(settings.get("to_console", False))
        )
        self._ssh_event_target = str(
            settings.get("ssh_event_target")
            or os.environ.get("PRODJ_SSH_EVENT_TARGET", "eventpipe@127.0.0.1")
        ).strip()
        self._ssh_setup_prompt_shown = False

        self._session_log_dir_var = tk.StringVar(
            value=str(
                settings.get("local_log_dir")
                or settings.get("session_log_dir")
                or "output/session_logs"
            ).strip()
        )

        # To allow unsubscribing, we need a unique reference to the callback function
        self._ssh_callback = lambda event: forwarder.ssh_event_push(event)
        self._console_callback = lambda event: console.print(build_console_table(event))
        self._ui_table_callback = lambda event: self.add_track_to_ui_table(event)

        self._create_widgets()
        self._start_live_view()
        self.parent.bind("<Destroy>", self._on_destroy, add="+")

        self._on_session_files_var_changed()
        self._on_table_var_changed()
        self._on_ssh_push_var_changed()
        self._on_console_var_changed()

    def _clear_tracks_list(self):
        self._tracks = []
        self._render_table()

    # region UI

    def _create_widgets(self):
        container = ttk.Frame(self.parent)
        container.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        output_controls = ttk.Frame(container)
        output_controls.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(output_controls, text="Outputs:").pack(side=tk.LEFT, padx=(0, 8))
        ttk.Checkbutton(
            output_controls,
            text="to session files (json+xml)",
            variable=self._to_session_files_var,
            command=self._on_session_files_var_changed,
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Checkbutton(
            output_controls,
            text="to table",
            variable=self._to_table_var,
            command=self._on_table_var_changed,
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Checkbutton(
            output_controls,
            text="to ssh event push",
            variable=self._to_ssh_push_var,
            command=self._on_ssh_push_var_changed,
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Checkbutton(
            output_controls,
            text="to ide console (live Dashboard)",
            variable=self._to_console_var,
            command=self._on_console_var_changed,
        ).pack(side=tk.LEFT, padx=(0, 8))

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
        self._session_log_dir_var.trace_add(
            "write", self._on_session_log_dir_var_changed
        )

        self.ssh_target_label = ttk.Label(
            controls,
            text=f"SSH target: {self._ssh_event_target}",
            foreground="gray",
        )
        self.ssh_target_label.pack(side=tk.RIGHT, padx=(8, 0))

        self.scroll = ScrollableFrame(container)
        self.scroll.pack(fill=tk.BOTH, expand=True)
        self.cards_frame = self.scroll.get_frame()

        # Status
        self.status_label = ttk.Label(container, text="Not started", foreground="gray")
        self.status_label.pack(anchor="w", pady=(5, 0))

    def _set_status(self, text: str, foreground: str):
        self.status_label.config(text=text, foreground=foreground)

    # endregion

    # region Live view

    def _toggle_live_view(self):
        if self._running:
            self._stop_live_view()
        else:
            self._start_live_view()

    def _start_live_view(self):
        if self._running:
            return

        # A new start always begins with a clean view.
        self._clear_tracks_list()

        if self._to_session_files_var.get() and self._session is None:
            self._session = Session(started_at=datetime.now())

        try:
            self._save_settings()
        except OSError:
            self._set_status("Could not save GUI settings", "orange")

        self._running = True
        self._ssh_setup_prompt_shown = False
        self._set_status("Live view running", "green")
        self.action_btn.config(text="Stop")

    def _stop_live_view(self, update_ui: bool = True):
        self._running = False
        if update_ui:
            self._set_status("Live view stopped", "gray")
            self.action_btn.config(text="Start")
            
        if self._to_session_files_var.get():
            self._session.end(self._tracks)
            save_session_to_files(
                # self._session,
                # self._tracks,
                # self._get_session_log_dir(),
                self._session, [d["track"] for d in self._tracks], self._get_session_log_dir()
            )

    def add_track_to_ui_table(self, event):
        if not self._running:
            return
        self._tracks.append(event)
        self._render_table()

    def _render_table(self):
        # Clear previous UI widgets
        for widget in self.cards_frame.winfo_children():
            widget.destroy()

        self._cards.clear()

        if len(self._tracks) == 0:
            self._set_status(
                f"Waiting for history updates... {datetime.now().strftime('%H:%M:%S')}",
                "gray",
            )
            return

        for rank, track in enumerate(self._tracks, start=1):
            card = ttk.Frame(self.cards_frame, style="Card.TFrame", padding=10)
            card.pack(fill=tk.X, padx=6, pady=5)
            self._cards.append(card)

            title = track["track"].title or "Unknown"
            artist = track["track"].artist or "Unknown"
            ttk.Label(
                card,
                text=f"#{rank}  {title} — {artist}",
                style="Title.TLabel",
            ).pack(anchor="w")

            album = track["track"].album or "?"
            genre = track["track"].genre or "?"
            label = track["track"].label or "?"
            bpm = f"{track['track'].bpm:.1f}" if track["track"].bpm else "?"
            state = track["track"].state.value.upper() if track["track"].state else "?"
            deck = track["channel"].replace("channel_", "") if track["channel"] else "?"
            played = track["timestamp"]

            ttk.Label(
                card,
                text=(
                    f"state {state}  |  BPM {bpm}  |  deck {deck}  |  "
                    f"album {album}  |  genre {genre}  |  label {label}"
                ),
                style="Mono.TLabel",
            ).pack(anchor="w", pady=(4, 0))

            ttk.Label(
                card,
                text=f"last played {played}",
                style="Dim.TLabel",
            ).pack(anchor="w", pady=(2, 0))

        self._set_status(
            f"Showing {len(self._tracks)} recent tracks — {datetime.now().strftime('%H:%M:%S')}",
            "green",
        )

    # endregion

    def _on_destroy(self, event=None):
        if event is not None and event.widget is not self.parent:
            return

        if self._to_session_files_var.get():
            self._session.end(self._tracks)
            save_session_to_files(
                # self._session,
                # self._tracks,
                # self._get_session_log_dir(),
                self._session, [d["track"] for d in self._tracks], self._get_session_log_dir()
            )

        self._stop_live_view(update_ui=False)

    def _on_outputs_changed(self):
        try:
            self._save_settings()
        except OSError:
            self._set_status("Could not save GUI settings", "orange")

    def _on_session_files_var_changed(self):
        self._on_outputs_changed()

    def _on_table_var_changed(self):
        if self._to_table_var.get():
            orchestrator.subscribe(self._ui_table_callback)
        else:
            orchestrator.unsubscribe(self._ui_table_callback)
            self._clear_tracks_list()

    def _on_ssh_push_var_changed(self):
        self._on_outputs_changed()
        if self._to_ssh_push_var.get():
            orchestrator.subscribe(self._ssh_callback)
        else:
            orchestrator.unsubscribe(self._ssh_callback)

    def _on_console_var_changed(self):
        self._on_outputs_changed()
        if self._to_console_var.get():
            orchestrator.subscribe(self._console_callback)
        else:
            orchestrator.unsubscribe(self._console_callback)

    # region Settings

    def _load_settings(self) -> dict:
        try:
            if not self._settings_path.exists():
                return {}
            data = json.loads(self._settings_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
            return {}
        except (OSError, ValueError, TypeError):
            return {}

    def _get_session_log_dir(self) -> str:
        value = self._session_log_dir_var.get().strip()
        if not value:
            value = self._default_session_log_dir
            self._session_log_dir_var.set(value)
        return value

    def _save_settings(self) -> None:
        self._settings_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "local_log_dir": self._get_session_log_dir(),
            "to_log_file": self._to_session_files_var.get(),
            "to_table": self._to_table_var.get(),
            "to_ssh_push": self._to_ssh_push_var.get(),
            "ssh_event_target": self._ssh_event_target,
            "to_console": self._to_console_var.get(),
        }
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
                self._save_settings()
            except OSError:
                self._set_status("Could not save GUI settings", "orange")

    def _on_session_log_dir_var_changed(self, *args):
        self.session_log_dir_label.config(text=self._session_log_dir_var.get())

    # endregion
