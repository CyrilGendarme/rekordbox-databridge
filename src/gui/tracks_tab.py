import tkinter as tk
from tkinter import ttk
from tkinter import filedialog
from datetime import datetime
import os
import json
import platform
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

from .widgets import InfoLabel, ScrollableFrame
from ..rekordbox_data_pooling.bridge import RekordboxBridge
from ..rekordbox_data_pooling.models import Session, TrackInfo
from ..session_handlers import save_session_to_files

class TracksTab:
    """Tracks tab showing recently played tracks in a live in-app view."""

    def __init__(self, parent_frame: ttk.Frame):
        self.parent = parent_frame
        self._bridge: Optional[RekordboxBridge] = None
        self._running = False
        self._refresh_job_id: Optional[str] = None
        self._last_signature: tuple = ()
        self._cards: List[ttk.Frame] = []
        self._settings_path = Path("output") / "gui_settings.json"
        self._default_session_log_dir = os.environ.get(
            "PRODJ_LOCAL_LOG_DIR", "output/session_logs"
        )

        settings = self._load_settings()
        default_to_log = self._env_enabled("PRODJ_USE_SESSION", False)
        # Keep backward compatibility with older GUI setting key: to_log_file.
        self._to_session_files_var = tk.BooleanVar(
            value=bool(settings.get("to_log_file", default_to_log))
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

        session_log_dir = str(
            settings.get("local_log_dir")
            or settings.get("session_log_dir")
            or self._default_session_log_dir
        ).strip()
        self._session_log_dir_var = tk.StringVar(
            value=session_log_dir or self._default_session_log_dir
        )

        self._create_widgets()
        self._start_live_view()
        self.parent.bind("<Destroy>", self._on_destroy, add="+")

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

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
            command=self._on_outputs_changed,
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Checkbutton(
            output_controls,
            text="to table",
            variable=self._to_table_var,
            command=self._on_outputs_changed,
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Checkbutton(
            output_controls,
            text="to ssh event push",
            variable=self._to_ssh_push_var,
            command=self._on_outputs_changed,
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Checkbutton(
            output_controls,
            text="to ide console (live Dashboard)",
            variable=self._to_console_var,
            command=self._on_outputs_changed,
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
        self._session_log_dir_var.trace_add("write", self._on_session_log_dir_var_changed)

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

        if self._to_ssh_push_var.get():
            self._set_status("Ensuring SSH event push is ready...", "gray")
            self._safe_update_idletasks()
            ok, message = self._ensure_ssh_event_push_ready()
            if not ok:
                self._set_status(f"SSH event push setup failed: {message}", "red")
                self._prompt_ssh_setup(message)
                return

        # A new start always begins with a clean view.
        self._clear_cards(reset_signature=True)

        # Start always uses a fresh bridge instance so session/time state is reset.
        if self._bridge is not None:
            try:
                self._bridge.stop()
            except Exception:
                pass

        use_session = self._to_session_files_var.get()
        try:
            self._save_settings()
        except OSError:
            self._set_status("Could not save GUI settings", "orange")
        session = (
            Session.now(on_session_end=self._on_session_end) if use_session else None
        )
        self._bridge = RekordboxBridge(session=session)

        self._bridge.start()
        self._running = True
        self._ssh_setup_prompt_shown = False
        self._set_status("Live view running", "green")
        self._set_action_button_text("Stop")
        self._refresh_from_bridge()

    def _stop_live_view(self, update_ui: bool = True):
        if self._refresh_job_id is not None:
            try:
                self.parent.after_cancel(self._refresh_job_id)
            except tk.TclError:
                pass
            finally:
                self._refresh_job_id = None

        if self._bridge and self._running:
            self._bridge.stop()
        self._running = False
        if update_ui:
            self._set_status("Live view stopped", "gray")
            self._set_action_button_text("Start")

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
            if self._to_table_var.get():
                self._render_tracks(players)
            else:
                self._clear_cards(reset_signature=False)
                self._set_status(
                    (
                        f"Table output disabled (tracks in memory: {len(players)})"
                        f" — {datetime.now().strftime('%H:%M:%S')}"
                    ),
                    "gray",
                )
            if self._to_console_var.get():
                self._emit_console_dashboard(players)
            if self._to_ssh_push_var.get():
                self._emit_ssh_event_push(players)

        try:
            self._refresh_job_id = self.parent.after(400, self._refresh_from_bridge)
        except tk.TclError:
            self._refresh_job_id = None

    def _ensure_ssh_event_push_ready(self) -> tuple[bool, str]:
        root_dir = Path(__file__).resolve().parents[2]
        system = platform.system()

        if system == "Windows":
            script = (
                root_dir
                / "submodules"
                / "ssh-event-push"
                / "windows"
                / "client-send.ps1"
            )
        elif system == "Linux":
            script = (
                root_dir / "submodules" / "ssh-event-push" / "linux" / "client-send.sh"
            )
        else:
            return False, f"unsupported OS: {system}"

        if not self._ssh_event_target:
            return False, "PRODJ_SSH_EVENT_TARGET is empty"

        if not script.exists():
            return False, f"client-send script not found: {script}"

        return True, "ok"

    def _prompt_ssh_setup(self, reason: str):
        if self._ssh_setup_prompt_shown:
            return
        self._ssh_setup_prompt_shown = True

        root_dir = Path(__file__).resolve().parents[2]
        system = platform.system()

        if system == "Windows":
            server_setup = (
                root_dir
                / "submodules"
                / "ssh-event-push"
                / "windows"
                / "server-setup.ps1"
            )
            client_setup = (
                root_dir
                / "submodules"
                / "ssh-event-push"
                / "windows"
                / "client-setup.ps1"
            )
            command_hint = (
                "Run in an elevated PowerShell for server setup, then normal shell for client setup.\n\n"
                f"Server:\n& '{server_setup}'\n\n"
                f"Client:\n& '{client_setup}' -Server '{self._ssh_event_target}'"
            )
        elif system == "Linux":
            server_setup = (
                root_dir / "submodules" / "ssh-event-push" / "linux" / "server-setup.sh"
            )
            client_setup = (
                root_dir / "submodules" / "ssh-event-push" / "linux" / "client-setup.sh"
            )
            command_hint = (
                "Run these commands:\n\n"
                f"sudo bash '{server_setup}'\n"
                f"bash '{client_setup}' '{self._ssh_event_target}'"
            )
        else:
            command_hint = "Unsupported OS for setup instructions."

        message = (
            f"SSH event target is not available:\n{self._ssh_event_target}\n\n"
            f"Reason: {reason}\n\n"
            "Please run ssh-event-push setup scripts, then retry Start.\n\n"
            f"Suggested command:\n{command_hint}"
        )
        self._show_copyable_message("SSH event push setup required", message)

    def _emit_ssh_event_push(self, players: Dict[int, TrackInfo]):
        if not players:
            return

        rank = min(players)
        track = players[rank]
        event = json.dumps(
            {
                "type": "track_update",
                "rank": rank,
                "track_id": track.track_id,
                "title": track.title,
                "artist": track.artist,
                "state": track.state.value,
                "played_at": track.last_played_at,
            },
            ensure_ascii=True,
        )

        root_dir = Path(__file__).resolve().parents[2]
        system = platform.system()

        if system == "Windows":
            script = (
                root_dir
                / "submodules"
                / "ssh-event-push"
                / "windows"
                / "client-send.ps1"
            )
            cmd = [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-Server",
                self._ssh_event_target,
                "-Event",
                event,
            ]
        elif system == "Linux":
            script = (
                root_dir / "submodules" / "ssh-event-push" / "linux" / "client-send.sh"
            )
            cmd = ["bash", str(script), self._ssh_event_target, event]
        else:
            self._set_status(f"SSH push skipped (unsupported OS: {system})", "orange")
            return

        if not script.exists():
            self._set_status("SSH push skipped (client-send script missing)", "orange")
            if not self._ssh_setup_prompt_shown:
                self._prompt_ssh_setup("client-send script missing")
            return

        try:
            result = subprocess.run(
                cmd,
                cwd=str(root_dir),
                text=True,
                capture_output=True,
                timeout=15,
            )
        except Exception as exc:
            self._set_status(f"SSH push error: {exc}", "red")
            if not self._ssh_setup_prompt_shown:
                self._prompt_ssh_setup(str(exc))
            return

        if result.returncode != 0:
            stderr = (result.stderr or "").strip()
            stdout = (result.stdout or "").strip()
            details = stderr or stdout or f"exit code {result.returncode}"
            lines = [line.strip() for line in details.splitlines() if line.strip()]
            reason = lines[-1] if lines else f"exit code {result.returncode}"
            self._set_status(f"SSH push failed: {reason}", "red")
            if not self._ssh_setup_prompt_shown:
                self._prompt_ssh_setup(reason)

    def _render_tracks(self, players: Dict[int, TrackInfo]):
        self._clear_cards(reset_signature=False)

        if not players:
            ttk.Label(self.cards_frame, text="No tracks played yet.", style="Dim.TLabel").pack(
                anchor="w", padx=8, pady=8
            )
            self._set_status(
                f"Waiting for history updates... {datetime.now().strftime('%H:%M:%S')}",
                "gray",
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

        self._set_status(
            f"Showing {len(players)} recent tracks — {datetime.now().strftime('%H:%M:%S')}",
            "green",
        )

    def _clear_cards(self, reset_signature: bool = True):
        if not self._widget_exists(self.cards_frame):
            return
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
        self._stop_live_view(update_ui=False)

    def _on_outputs_changed(self):
        try:
            self._save_settings()
        except OSError:
            self._set_status("Could not save GUI settings", "orange")

        if not self._to_table_var.get():
            self._clear_cards(reset_signature=False)
        elif self._running and self._bridge:
            self._render_tracks(self._bridge.active_players)

    def _emit_console_dashboard(self, players: Dict[int, TrackInfo]):
        stamp = datetime.now().strftime("%H:%M:%S")
        print(f"\n[GUI Dashboard {stamp}] tracks={len(players)}")
        for rank, track in sorted(players.items()):
            title = track.title or "?"
            artist = track.artist or "?"
            state = track.state.value.upper()
            deck = track.source_deck if track.source_deck is not None else "?"
            played = self._fmt_played_at(track.last_played_at)
            print(
                f"#{rank} {title} - {artist} | {state} | deck={deck} | played={played}"
            )

    def _on_session_end(self, session: Session, tracks: List[TrackInfo]):
        if self._to_session_files_var.get():
            save_session_to_files(session, tracks, self._get_session_log_dir())

    @staticmethod
    def _env_enabled(name: str, default: bool) -> bool:
        value = os.environ.get(name)
        if value is None:
            return default
        return value.strip().lower() in {"1", "true", "yes", "on"}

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
        if self._widget_exists(self.session_log_dir_label):
            self.session_log_dir_label.config(text=self._session_log_dir_var.get())

    @staticmethod
    def _widget_exists(widget) -> bool:
        try:
            return widget is not None and bool(widget.winfo_exists())
        except tk.TclError:
            return False

    def _set_status(self, text: str, foreground: str):
        if self._widget_exists(getattr(self, "status_label", None)):
            self.status_label.config(text=text, foreground=foreground)

    def _set_action_button_text(self, text: str):
        if self._widget_exists(getattr(self, "action_btn", None)):
            self.action_btn.config(text=text)

    def _safe_update_idletasks(self):
        if self._widget_exists(self.parent):
            try:
                self.parent.update_idletasks()
            except tk.TclError:
                pass

    def _show_copyable_message(self, title: str, message: str):
        if not self._widget_exists(self.parent):
            return

        dialog = tk.Toplevel(self.parent)
        dialog.title(title)
        dialog.transient(self.parent.winfo_toplevel())
        dialog.grab_set()
        dialog.minsize(640, 320)
        dialog.geometry("900x420")

        container = ttk.Frame(dialog, padding=12)
        container.pack(fill=tk.BOTH, expand=True)

        ttk.Label(
            container,
            text="Remote push setup is required before continuing. You can copy this text:",
        ).pack(anchor="w", pady=(0, 8))

        text_frame = ttk.Frame(container)
        text_frame.pack(fill=tk.BOTH, expand=True)

        text_widget = tk.Text(text_frame, wrap="word", height=16)
        scrollbar = ttk.Scrollbar(text_frame, orient="vertical", command=text_widget.yview)
        text_widget.configure(yscrollcommand=scrollbar.set)

        text_widget.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        text_widget.insert("1.0", message)
        text_widget.focus_set()

        btn_row = ttk.Frame(container)
        btn_row.pack(fill=tk.X, pady=(10, 0))

        def _copy_text():
            try:
                dialog.clipboard_clear()
                dialog.clipboard_append(message)
                self._set_status("Setup command copied to clipboard", "green")
            except tk.TclError:
                pass

        ttk.Button(btn_row, text="Copy", command=_copy_text).pack(side=tk.LEFT)
        ttk.Button(btn_row, text="Close", command=dialog.destroy).pack(side=tk.RIGHT)

        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        self.parent.wait_window(dialog)
