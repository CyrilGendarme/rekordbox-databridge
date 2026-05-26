import tkinter as tk
from tkinter import ttk
from tkinter import filedialog
from datetime import datetime
import os
import json
import platform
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
        self._refresh_job_id: Optional[str] = None
        self._last_signature: tuple = ()
        self._cards: List[ttk.Frame] = []
        self._settings_path = Path("output") / "gui_settings.json"
        self._default_session_log_dir = os.environ.get(
            "PRODJ_LOCAL_LOG_DIR", "output/session_logs"
        )
        self._smb_log_dir = os.environ.get(
            "PRODJ_SMB_LOG_DIR",
            os.environ.get("PRODJ_SESSION_LOG_DIR", "Z:/rekordbox/session_logs"),
        )

        settings = self._load_settings()
        default_to_log = self._env_enabled("PRODJ_USE_SESSION", False)
        self._to_log_file_var = tk.BooleanVar(
            value=bool(settings.get("to_log_file", default_to_log))
        )
        self._to_table_var = tk.BooleanVar(value=bool(settings.get("to_table", True)))
        self._to_smb_var = tk.BooleanVar(value=bool(settings.get("to_smb", False)))
        self._to_console_var = tk.BooleanVar(
            value=bool(settings.get("to_console", False))
        )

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
            text="to log file",
            variable=self._to_log_file_var,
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
            text="to smb",
            variable=self._to_smb_var,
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

        self.smb_log_dir_label = ttk.Label(
            controls,
            text=f"SMB target: {self._smb_log_dir}",
            foreground="gray",
        )
        self.smb_log_dir_label.pack(side=tk.RIGHT, padx=(8, 0))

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

        if self._to_smb_var.get():
            self._set_status("Ensuring SMB share is ready...", "gray")
            self._safe_update_idletasks()
            ok, message = self._ensure_smb_share_ready()
            if not ok:
                self._set_status(f"SMB setup failed: {message}", "red")
                self._prompt_smb_admin_setup(message)
                return

        # A new start always begins with a clean view.
        self._clear_cards(reset_signature=True)

        # Start always uses a fresh bridge instance so session/time state is reset.
        if self._bridge is not None:
            try:
                self._bridge.stop()
            except Exception:
                pass

        use_session = self._to_log_file_var.get() or self._to_smb_var.get()
        session_log_dir = self._get_session_log_dir()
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

        try:
            self._refresh_job_id = self.parent.after(400, self._refresh_from_bridge)
        except tk.TclError:
            self._refresh_job_id = None

    def _ensure_smb_share_ready(self) -> tuple[bool, str]:
        writable, reason = self._probe_output_dir_writable(self._smb_log_dir)
        if writable:
            return True, "smb target writable"
        return False, f"SMB target not writable ({reason})"

    def _prompt_smb_admin_setup(self, reason: str):
        root_dir = Path(__file__).resolve().parents[2]
        system = platform.system()

        if system == "Windows":
            script = (
                root_dir
                / "submodules"
                / "smb-template"
                / "scripts"
                / "windows"
                / "server"
                / "create-smb-share.ps1"
            )
            share_name = os.environ.get("PRODJ_SMB_SHARE_NAME", "LabShare")
            share_path = os.environ.get("PRODJ_SMB_SHARE_PATH", r"C:\SMB\LabShare")
            share_user = os.environ.get("PRODJ_SMB_SHARE_USER", "smbuser")
            allowed_subnet = os.environ.get(
                "PRODJ_SMB_ALLOWED_SUBNET", "192.168.1.0/24"
            )
            command_hint = (
                f"Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass\n"
                f"& '{script}' -ShareName '{share_name}' -SharePath '{share_path}' "
                f"-ShareUser '{share_user}' -SharePassword '<password>' -AllowedSubnet '{allowed_subnet}'"
            )
        elif system == "Linux":
            script = (
                root_dir
                / "submodules"
                / "smb-template"
                / "scripts"
                / "linux"
                / "server"
                / "create-smb-share.sh"
            )
            share_name = os.environ.get("PRODJ_SMB_SHARE_NAME", "LabShare")
            share_path = os.environ.get("PRODJ_SMB_SHARE_PATH", "/srv/samba/labshare")
            share_user = os.environ.get("PRODJ_SMB_SHARE_USER", "smbuser")
            allowed_subnet = os.environ.get(
                "PRODJ_SMB_ALLOWED_SUBNET", "192.168.1.0/24"
            )
            command_hint = (
                f"sudo bash '{script}' --share-name '{share_name}' --share-path '{share_path}' "
                f"--share-user '{share_user}' --share-password '<password>' --allowed-subnet '{allowed_subnet}'"
            )
        else:
            command_hint = "Unsupported OS for automatic SMB setup instructions."

        message = (
            f"SMB target is not available:\n{self._smb_log_dir}\n\n"
            f"Reason: {reason}\n\n"
            "Please run the SMB server setup script with administrator/root rights, then retry Start.\n\n"
            f"Suggested command:\n{command_hint}"
        )
        self._show_copyable_message("SMB setup required", message)

    @staticmethod
    def _probe_output_dir_writable(path_str: str) -> tuple[bool, str]:
        try:
            target = Path(path_str)
            target.mkdir(parents=True, exist_ok=True)
            probe = (
                target
                / f".write_probe_{os.getpid()}_{int(datetime.now().timestamp())}.tmp"
            )
            probe.write_text("ok\n", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return True, "ok"
        except Exception as exc:
            return False, str(exc)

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
        if self._to_log_file_var.get():
            save_session_to_txt(session, tracks, self._get_session_log_dir())

        if self._to_smb_var.get():
            save_session_to_txt(session, tracks, self._smb_log_dir)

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
            "to_log_file": self._to_log_file_var.get(),
            "to_table": self._to_table_var.get(),
            "to_smb": self._to_smb_var.get(),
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
            text="SMB setup is required before continuing. You can copy this text:",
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
                self._set_status("SMB setup command copied to clipboard", "green")
            except tk.TclError:
                pass

        ttk.Button(btn_row, text="Copy", command=_copy_text).pack(side=tk.LEFT)
        ttk.Button(btn_row, text="Close", command=dialog.destroy).pack(side=tk.RIGHT)

        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        self.parent.wait_window(dialog)
