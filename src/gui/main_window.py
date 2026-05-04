import tkinter as tk
from tkinter import ttk, messagebox
from typing import Optional, Callable
from .theme import apply_theme, BG, BG_PANEL, ACCENT,  FG_DIM, BORDER, FONT_TITLE, FONT_MONO_SM


class MainWindow:
    """Main application window for track set generation."""

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Rekordbox Tracks Name Standardisation")
        self.root.geometry("1280x820")
        self.root.minsize(900, 600)
        self.root.state("zoomed")  # start maximized on Windows

        apply_theme(self.root)

        self._create_widgets()

    def _create_widgets(self):
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        # ── Header ───────────────────────────────────────────────────────
        header = tk.Frame(self.root, bg=BG_PANEL, height=52)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_propagate(False)

        tk.Label(
            header, text="  // REKORDBOX TRACKS NAME STANDARDISATION",
            bg=BG_PANEL, fg=ACCENT, font=FONT_TITLE,
        ).pack(side=tk.LEFT, padx=(18, 0))

        # Accent underline
        tk.Frame(self.root, bg=ACCENT, height=1).grid(row=0, column=0, sticky="sew")

        # ── Tracks content (no notebook) ────────────────────────────────
        from .tracks_tab import TracksTab

        content_frame = ttk.Frame(self.root)
        content_frame.grid(row=1, column=0, sticky="nsew")

        self.tracks_tab = TracksTab(content_frame)

        # ── Status bar ───────────────────────────────────────────────────
        tk.Frame(self.root, bg=BORDER, height=1).grid(row=2, column=0, sticky="ew")

        status_bar = tk.Frame(self.root, bg=BG_PANEL, height=26)
        status_bar.grid(row=3, column=0, sticky="ew")
        status_bar.grid_propagate(False)

        self._status_var = tk.StringVar(value="ready.")
        tk.Label(
            status_bar, textvariable=self._status_var,
            bg=BG_PANEL, fg=FG_DIM, font=FONT_MONO_SM, anchor="w",
        ).pack(side=tk.LEFT, padx=14, fill=tk.Y)

        tk.Label(
            status_bar, text="v1.0",
            bg=BG_PANEL, fg=ACCENT, font=FONT_MONO_SM,
        ).pack(side=tk.RIGHT, padx=14)

    # ── Public API (called by AppController) ─────────────────────────────

    def set_status(self, message: str):
        self._status_var.set(message)

    def set_tracks(self, tracks):
        self.tracks_tab.set_tracks(tracks)

    def show_info(self, title: str, message: str):
        messagebox.showinfo(title, message, parent=self.root)

    def show_error(self, title: str, message: str):
        messagebox.showerror(title, message, parent=self.root)

    def show_warning(self, title: str, message: str):
        messagebox.showwarning(title, message, parent=self.root)

    def run(self):
        self.root.mainloop()
