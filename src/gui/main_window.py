from PyQt6.QtWidgets import QWidget

from qt_ui_kit import AppShell

from .qt_app import get_app, run_app


class MainWindow:
    """Main application window for track set generation."""

    def __init__(self):
        get_app()
        self._create_widgets()

        # `root` is the top-level window (was the Tk root); other windows use it as parent.
        self.root = self.shell
        self.root.resize(1280, 820)
        self.root.setMinimumSize(900, 600)
        self.root.showMaximized()

    def _create_widgets(self):
        # Header / content tabs / status bar from the shared UI kit.
        self.shell = AppShell(
            title="Rekordbox Tracks Name Standardisation",
            version="v1.0",
            status="ready.",
        )
        self.notebook = self.shell.notebook

        # ── Tracks content ───────────────────────────────────────────────
        from .played_tracks_forward_tab import PlayedTracksForwardTab

        content_frame = QWidget()
        self.notebook.addTab(content_frame, "Tracks")

        self.played_tracks_forward_tab = PlayedTracksForwardTab(content_frame)

    def run(self):
        run_app()
