"""Optional GUI: browse the Rekordbox collection and push tracks as caught tracks."""

import logging
from typing import Callable, Optional

from PyQt6.QtCore import QModelIndex, Qt
from PyQt6.QtWidgets import QHeaderView, QLabel, QPushButton, QWidget

from ..rekordbox_data_pooling.db_reader import RekordboxDBReader
from ..rekordbox_data_pooling.models import TrackInfo
from qt_ui_kit import SearchBar, SortableTable, dim_label, hbox, title_label, vbox
from qt_ui_kit.theme import SPACE_LG, SPACE_MD, SPACE_SM

from .qt_app import get_app, run_app, safe_slot

logger = logging.getLogger(__name__)

PUSH_LABEL = "▶ Push"
COLUMNS = [
    ("title", 280),
    ("artist", 200),
    ("album", 160),
    ("genre", 110),
    ("bpm", 60),
    ("key", 60),
    ("length", 60),
    ("rating", 60),
    ("plays", 50),
    ("push", 80),
]


def _fmt_length(seconds: Optional[int]) -> str:
    if not seconds:
        return ""
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def _row_values(t: TrackInfo) -> tuple:
    return (
        t.title or "",
        t.artist or "",
        t.album or "",
        t.genre or "",
        f"{t.bpm:.1f}" if t.bpm else "",
        t.key or "",
        _fmt_length(t.duration_ms),
        t.rating or 0,
        t.play_count or 0,
        PUSH_LABEL,
    )


class CollectionWindow:
    """Sortable / filterable table of the collection with a Push button per row.

    `on_push(track)` is called when a row's Push cell is clicked.
    Pass `master` (a Qt window) to open as a child window of an existing app;
    otherwise it is a standalone window and `run()` runs the Qt event loop.
    """

    def __init__(
        self,
        on_push: Callable[[TrackInfo], None],
        master: Optional[QWidget] = None,
    ):
        self._on_push = on_push
        self._owns_root = master is None
        get_app()
        self.root = QWidget(master, Qt.WindowType.Window)
        self.root.setWindowTitle("Rekordbox collection")
        self.root.resize(1200, 700)

        self._tracks: dict[str, TrackInfo] = {}
        self._all: list[TrackInfo] = []
        self._create_widgets()
        self.root.show()
        self._fit_columns()
        self._load_collection()

    def _create_widgets(self) -> None:
        refresh = safe_slot(self._refresh)
        self.search_bar = SearchBar(on_search=refresh, width=40)
        reload_btn = QPushButton("Reload")
        reload_btn.clicked.connect(safe_slot(self._load_collection))
        top = hbox(
            title_label("Collection"),
            SPACE_LG - SPACE_SM,
            QLabel("Filter:"),
            self.search_bar,
            reload_btn,
            None,
        )

        self.table = SortableTable(columns=COLUMNS, on_sort=refresh)
        self.table.view.clicked.connect(
            lambda index: safe_slot(lambda: self._on_click(index))()
        )

        self.status_label = dim_label("loading...")

        vbox(top, self.table, self.status_label, margins=SPACE_MD, parent=self.root)
        self.root.layout().setStretch(1, 1)
        self.search_bar.entry.setFocus()

    def _fit_columns(self) -> None:
        """Keep letter-spaced headings readable and the Push column visible.

        Runs once the window is shown (the kit sets heading fonts on first show):
        no column is narrower than its heading, and the title column takes the
        free width instead of the last one.
        """
        header = self.table.view.horizontalHeader()
        header.setStretchLastSection(False)
        for section, (_name, width) in enumerate(COLUMNS):
            header.resizeSection(section, max(width, header.sectionSizeHint(section)))
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)

    def _set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def _load_collection(self) -> None:
        reader = RekordboxDBReader()
        if not reader.connect():
            self._set_status("Cannot open the Rekordbox database.")
            return
        try:
            self._all = reader.get_all_tracks()
        except Exception as exc:
            logger.error("Collection load failed: %s", exc)
            self._set_status(f"Collection load failed: {exc}")
            return
        finally:
            reader.disconnect()
        self._refresh()

    def _matches(self, track: TrackInfo, words: list[str]) -> bool:
        haystack = " ".join(
            str(v or "") for v in (track.title, track.artist, track.album, track.genre, track.key, track.label)
        ).lower()
        return all(w in haystack for w in words)

    def _sort_key(self, column: str) -> Callable[[TrackInfo], object]:
        getters = {
            "title": lambda t: (t.title or "").lower(),
            "artist": lambda t: (t.artist or "").lower(),
            "album": lambda t: (t.album or "").lower(),
            "genre": lambda t: (t.genre or "").lower(),
            "bpm": lambda t: t.bpm or 0,
            "key": lambda t: (t.key or "").lower(),
            "length": lambda t: t.duration_ms or 0,
            "rating": lambda t: t.rating or 0,
            "plays": lambda t: t.play_count or 0,
        }
        return getters.get(column, getters["title"])

    def _refresh(self) -> None:
        words = self.search_bar.get_text().lower().split()
        tracks = [t for t in self._all if self._matches(t, words)]
        if self.table.sort_column and self.table.sort_column != "push":
            tracks.sort(key=self._sort_key(self.table.sort_column), reverse=self.table.sort_reverse)

        self.table.clear()
        self._tracks.clear()
        ids = self.table.insert_many(_row_values(t) for t in tracks)
        self._tracks.update(zip(ids, tracks))
        self._set_status(f"{len(tracks)} / {len(self._all)} tracks — click '{PUSH_LABEL}' to send a track")

    def _on_click(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        # Last column is the push "button".
        if index.column() != len(COLUMNS) - 1:
            return
        self._push(self.table.model.ids[index.row()])

    def _push(self, item_id: str) -> None:
        track = self._tracks.get(item_id)
        if track is None:
            return
        try:
            self._on_push(track)
        except Exception as exc:
            logger.error("Push failed: %s", exc)
            self._set_status(f"Push failed: {exc}")
            return
        self._set_status(f"Pushed: {track.title} — {track.artist}")

    def run(self) -> None:
        run_app()
