"""Optional GUI: browse the Rekordbox collection and push tracks as caught tracks."""

import logging
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from ..rekordbox_data_pooling.db_reader import RekordboxDBReader
from ..rekordbox_data_pooling.models import TrackInfo
from .theme import ACCENT, BG, BG_INPUT, BG_PANEL, FG, FG_DIM, FONT_TITLE, apply_theme
from .widgets.sortable_treeview import SortableTreeview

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
    Pass `master` to open as a Toplevel of an existing Tk app; otherwise it owns a Tk root.
    """

    def __init__(
        self,
        on_push: Callable[[TrackInfo], None],
        master: Optional[tk.Misc] = None,
    ):
        self._on_push = on_push
        self._owns_root = master is None
        self.root = tk.Tk() if master is None else tk.Toplevel(master)
        self.root.title("Rekordbox collection")
        self.root.geometry("1100x700")
        if self._owns_root:
            apply_theme(self.root)

        self._tracks: dict[str, TrackInfo] = {}
        self._all: list[TrackInfo] = []
        self._search_var = tk.StringVar()
        self._status_var = tk.StringVar(value="loading...")
        self._create_widgets()
        self._load_collection()

    def _create_widgets(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        style = ttk.Style(self.root)
        style.configure("Treeview", background=BG_INPUT, fieldbackground=BG_INPUT, foreground=FG, rowheight=24)
        style.configure("Treeview.Heading", background=BG_PANEL, foreground=ACCENT)
        style.map("Treeview", background=[("selected", "#4a3fa0")])

        top = ttk.Frame(self.root)
        top.grid(row=0, column=0, sticky="ew", padx=10, pady=10)
        tk.Label(top, text="// COLLECTION", bg=BG, fg=ACCENT, font=FONT_TITLE).pack(side=tk.LEFT, padx=(0, 16))
        ttk.Label(top, text="Filter:").pack(side=tk.LEFT, padx=(0, 6))
        entry = ttk.Entry(top, textvariable=self._search_var, width=40)
        entry.pack(side=tk.LEFT)
        entry.focus_set()
        self._search_var.trace_add("write", lambda *_: self._refresh())
        ttk.Button(top, text="Reload", command=self._load_collection).pack(side=tk.LEFT, padx=8)

        self.table = SortableTreeview(
            self.root, columns=COLUMNS, on_sort=lambda _col: self._refresh()
        )
        self.table.grid(row=1, column=0, sticky="nsew", padx=10)
        self.table.bind("<Button-1>", self._on_click)

        tk.Label(
            self.root, textvariable=self._status_var, bg=BG, fg=FG_DIM, anchor="w"
        ).grid(row=2, column=0, sticky="ew", padx=10, pady=6)

    def _load_collection(self) -> None:
        reader = RekordboxDBReader()
        if not reader.connect():
            self._status_var.set("Cannot open the Rekordbox database.")
            return
        try:
            self._all = reader.get_all_tracks()
        except Exception as exc:
            logger.error("Collection load failed: %s", exc)
            self._status_var.set(f"Collection load failed: {exc}")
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
        words = self._search_var.get().lower().split()
        tracks = [t for t in self._all if self._matches(t, words)]
        if self.table.sort_column and self.table.sort_column != "push":
            tracks.sort(key=self._sort_key(self.table.sort_column), reverse=self.table.sort_reverse)

        self.table.clear()
        self._tracks.clear()
        for t in tracks:
            self._tracks[self.table.insert(_row_values(t))] = t
        self._status_var.set(f"{len(tracks)} / {len(self._all)} tracks — click '{PUSH_LABEL}' to send a track")

    def _on_click(self, event) -> None:
        if self.table.identify_region(event.x, event.y) != "cell":
            return
        # Last column is the push "button".
        if self.table.identify_column(event.x) != f"#{len(COLUMNS)}":
            return
        self._push(self.table.identify_row(event.y))

    def _push(self, item_id: str) -> None:
        track = self._tracks.get(item_id)
        if track is None:
            return
        try:
            self._on_push(track)
        except Exception as exc:
            logger.error("Push failed: %s", exc)
            self._status_var.set(f"Push failed: {exc}")
            return
        self._status_var.set(f"Pushed: {track.title} — {track.artist}")

    def run(self) -> None:
        self.root.mainloop()
