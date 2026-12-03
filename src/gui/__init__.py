"""PyQt6 GUI for Rekordbox DataBridge, built on the shared qt_ui_kit."""

import sys
from pathlib import Path

# Shared UI kit lives in this repo's libs/tkinter-ui-kit git submodule. Make it
# importable even when it was not pip-installed (pip install -e "libs/tkinter-ui-kit[qt]"),
# including when this repo is itself used as a submodule by another project.
_UI_KIT_DIR = Path(__file__).resolve().parents[2] / "libs" / "tkinter-ui-kit"
if _UI_KIT_DIR.is_dir() and str(_UI_KIT_DIR) not in sys.path:
    sys.path.insert(0, str(_UI_KIT_DIR))
