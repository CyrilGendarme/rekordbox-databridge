from datetime import datetime
import os
import json
from pathlib import Path
from typing import List

from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QFrame,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)
from rich.console import Console

from qt_ui_kit import (
    InfoLabel,
    ScrollableFrame,
    accent_button,
    call_in_ui,
    dim_label,
    hbox,
    mono_label,
    set_role,
    title_label,
    vbox,
)
from qt_ui_kit.theme import SPACE_MD, SPACE_SM, SPACE_XS
from ..rekordbox_data_pooling.models import Session, TrackInfo
from ..session_handlers import save_session_to_files
from .qt_app import safe_slot
from output.to_ssh_event_push import Forwarder
from src.orchestrator import Orchestrator
from output.to_console import build_console_table

console = Console()
orchestrator = Orchestrator()
forwarder = Forwarder()


class PlayedTracksForwardTab:
    """Tracks tab showing recently played tracks in a live in-app view."""

    def __init__(self, parent_frame: QWidget):
        self.parent = parent_frame
        self._running = False
        self._destroyed = False
        self._cards: List[QFrame] = []
        self._settings_path = Path("output") / "gui_settings.json"
        self._tracks: List[TrackInfo] = []
        self._session = None

        settings = self._load_settings()
        # Keep backward compatibility with older GUI setting key: to_log_file.
        self._to_session_files_initial = bool(settings.get("to_log_file", False))
        self._to_table_initial = bool(settings.get("to_table", True))
        self._to_ssh_push_initial = bool(settings.get("to_ssh_push", False))
        self._to_console_initial = bool(settings.get("to_console", False))
        self._ssh_event_target = str(
            settings.get("ssh_event_target")
            or os.environ.get("PRODJ_SSH_EVENT_TARGET", "eventpipe@127.0.0.1")
        ).strip()
        self._ssh_setup_prompt_shown = False

        self._session_log_dir = str(
            settings.get("local_log_dir")
            or settings.get("session_log_dir")
            or "output/session_logs"
        ).strip()

        # To allow unsubscribing, we need a unique reference to the callback function
        self._ssh_callback = lambda event: forwarder.ssh_event_push(event)
        self._console_callback = lambda event: console.print(build_console_table(event))
        # Events are emitted from the orchestrator worker thread: hop onto the GUI thread.
        self._ui_table_callback = lambda event: call_in_ui(self.add_track_to_ui_table, event)

        self._create_widgets()
        self._start_live_view()
        # Tk ran this on the frame's <Destroy> (window closed): in Qt, closing the
        # main window ends the event loop, so run it when the application quits.
        QApplication.instance().aboutToQuit.connect(safe_slot(self._on_destroy))

        self._on_session_files_var_changed()
        self._on_table_var_changed()
        self._on_ssh_push_var_changed()
        self._on_console_var_changed()

    def _clear_tracks_list(self):
        self._tracks = []
        self._render_table()

    # region UI

    def _make_checkbox(self, text: str, checked: bool, on_change) -> QCheckBox:
        checkbox = QCheckBox(text)
        checkbox.setChecked(checked)
        checkbox.clicked.connect(safe_slot(on_change))
        return checkbox

    def _create_widgets(self):
        self._to_session_files_cb = self._make_checkbox(
            "to session files (json+xml)",
            self._to_session_files_initial,
            self._on_session_files_var_changed,
        )
        self._to_table_cb = self._make_checkbox(
            "to table", self._to_table_initial, self._on_table_var_changed
        )
        self._to_ssh_push_cb = self._make_checkbox(
            "to ssh event push", self._to_ssh_push_initial, self._on_ssh_push_var_changed
        )
        self._to_console_cb = self._make_checkbox(
            "to ide console (live Dashboard)",
            self._to_console_initial,
            self._on_console_var_changed,
        )
        output_controls = hbox(
            QLabel("Outputs:"),
            self._to_session_files_cb,
            self._to_table_cb,
            self._to_ssh_push_cb,
            self._to_console_cb,
            None,
        )

        info = InfoLabel("Live recently played tracks (updates automatically).")

        self.action_btn = accent_button("Start")
        self.action_btn.clicked.connect(safe_slot(self._toggle_live_view))

        self.session_log_dir_btn = QPushButton("Browse...")
        self.session_log_dir_btn.clicked.connect(safe_slot(self._browse_session_log_dir))

        self.session_log_dir_label = dim_label(self._session_log_dir)
        # Long paths must not widen the window: let the label shrink.
        self.session_log_dir_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )

        self.ssh_target_label = dim_label(f"SSH target: {self._ssh_event_target}")

        controls = hbox(
            self.action_btn,
            SPACE_XS,
            QLabel("Session logs:"),
            self.session_log_dir_btn,
            self.session_log_dir_label,
            self.ssh_target_label,
        )
        controls.setStretchFactor(self.session_log_dir_label, 1)

        self.scroll = ScrollableFrame()
        self.cards_frame = self.scroll.get_frame()
        self._cards_layout = self.scroll.get_layout()

        # Status
        self.status_label = dim_label("Not started")

        layout = vbox(
            output_controls,
            info,
            controls,
            self.scroll,
            self.status_label,
            spacing=SPACE_SM,
            margins=SPACE_MD,
            parent=self.parent,
        )
        layout.setStretchFactor(self.scroll, 1)

    def _set_status(self, text: str, role: str):
        """Show `text` in the status line; `role` is a kit label role (dim/success/warning)."""
        self.status_label.setText(text)
        set_role(self.status_label, role)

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

        if self._to_session_files_cb.isChecked() and self._session is None:
            self._session = Session(started_at=datetime.now())

        try:
            self._save_settings()
        except OSError:
            self._set_status("Could not save GUI settings", "warning")

        self._running = True
        self._ssh_setup_prompt_shown = False
        self._set_status("Live view running", "success")
        self.action_btn.setText("Stop")

    def _stop_live_view(self, update_ui: bool = True):
        self._running = False
        if update_ui:
            self._set_status("Live view stopped", "dim")
            self.action_btn.setText("Start")

        if self._to_session_files_cb.isChecked():
            self._session.end(self._tracks)
            save_session_to_files(
                # self._session,
                # self._tracks,
                # self._get_session_log_dir(),
                self._session, [d["track"] for d in self._tracks], self._get_session_log_dir()
            )

    def add_track_to_ui_table(self, event):
        """Append a played-track event to the view. Call on the GUI thread."""
        if not self._running:
            return
        self._tracks.append(event)
        self._render_table()

    def _render_table(self):
        # Clear previous UI widgets
        for card in self._cards:
            self._cards_layout.removeWidget(card)
            card.setParent(None)
            card.deleteLater()

        self._cards.clear()

        if len(self._tracks) == 0:
            self._set_status(
                f"Waiting for history updates... {datetime.now().strftime('%H:%M:%S')}",
                "dim",
            )
            return

        for rank, track in enumerate(self._tracks, start=1):
            title = track["track"].title or "Unknown"
            artist = track["track"].artist or "Unknown"
            title_lbl = title_label(f"#{rank}  {title} — {artist}")

            album = track["track"].album or "?"
            genre = track["track"].genre or "?"
            label = track["track"].label or "?"
            bpm = f"{track['track'].bpm:.1f}" if track["track"].bpm else "?"
            deck = track["channel"].replace("channel_", "") if track["channel"] else "?"
            played = track["timestamp"]

            meta_lbl = mono_label(
                f"BPM {bpm}  |  deck {deck}  |  "
                f"album {album}  |  genre {genre}  |  label {label}"
            )
            played_lbl = dim_label(f"last played {played}")
            for lbl in (title_lbl, meta_lbl):
                lbl.setWordWrap(True)

            # Labels are transparent: they sit on the card background.
            card = QFrame()
            set_role(card, "card")
            vbox(
                title_lbl,
                meta_lbl,
                played_lbl,
                spacing=SPACE_XS,
                margins=SPACE_MD,
                parent=card,
            )
            self._cards_layout.addWidget(card)
            self._cards.append(card)

        self._set_status(
            f"Showing {len(self._tracks)} recent tracks — {datetime.now().strftime('%H:%M:%S')}",
            "success",
        )

    # endregion

    def _on_destroy(self, event=None):
        if self._destroyed:
            return
        self._destroyed = True

        if self._to_session_files_cb.isChecked():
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
            self._set_status("Could not save GUI settings", "warning")

    def _on_session_files_var_changed(self):
        self._on_outputs_changed()

    def _on_table_var_changed(self):
        if self._to_table_cb.isChecked():
            orchestrator.subscribe(self._ui_table_callback)
        else:
            orchestrator.unsubscribe(self._ui_table_callback)
            self._clear_tracks_list()

    def _on_ssh_push_var_changed(self):
        self._on_outputs_changed()
        if self._to_ssh_push_cb.isChecked():
            orchestrator.subscribe(self._ssh_callback)
        else:
            orchestrator.unsubscribe(self._ssh_callback)

    def _on_console_var_changed(self):
        self._on_outputs_changed()
        if self._to_console_cb.isChecked():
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

    def _set_session_log_dir(self, value: str) -> None:
        self._session_log_dir = value
        self.session_log_dir_label.setText(value)

    def _get_session_log_dir(self) -> str:
        value = self._session_log_dir.strip()
        if not value:
            value = self._default_session_log_dir
            self._set_session_log_dir(value)
        return value

    def _save_settings(self) -> None:
        self._settings_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "local_log_dir": self._get_session_log_dir(),
            "to_log_file": self._to_session_files_cb.isChecked(),
            "to_table": self._to_table_cb.isChecked(),
            "to_ssh_push": self._to_ssh_push_cb.isChecked(),
            "ssh_event_target": self._ssh_event_target,
            "to_console": self._to_console_cb.isChecked(),
        }
        self._settings_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=True) + "\n",
            encoding="utf-8",
        )

    def _browse_session_log_dir(self):
        current = self._session_log_dir
        selected = QFileDialog.getExistingDirectory(
            self.parent,
            "Select Session Log Directory",
            current or self._default_session_log_dir,
        )
        if selected:
            self._set_session_log_dir(selected)
            try:
                self._save_settings()
            except OSError:
                self._set_status("Could not save GUI settings", "warning")

    # endregion
