# Rekordbox DataBridge

### Clone with the UI kit submodule

The GUI uses PyQt6 and the shared `qt_ui_kit` (theme and widgets), which lives in the
`tkinter-ui-kit` submodule (`libs/tkinter-ui-kit`):

    git clone --recurse-submodules <this repo>
    # or, in an existing clone:
    git submodule update --init

Then install dependencies with `pip install -r requirements.txt`, which installs PyQt6 and the
kit in editable mode (`pip install -e "./libs/tkinter-ui-kit[qt]"`).
`src/gui/__init__.py` also adds `libs/tkinter-ui-kit` to `sys.path`, so the GUI runs without the
kit's pip install (PyQt6 itself is still needed), including when this repo is used as a submodule
of another project (initialise submodules recursively there: `git submodule update --init --recursive`).

## Live Session Exports (JSON + XML)

The live session use case now stores played tracks as structured files instead of
a simple `.txt` log.

- Output directory: `output/session_logs` (configurable)
- File names: `session_YYYYMMDD_HHMMSS.json` and `session_YYYYMMDD_HHMMSS.xml`
- Trigger: session end callback (`on_session_end=save_session_to_files`)

### CLI

Enable session exports with:

```powershell
$env:PRODJ_USE_SESSION="1"
python main.py
```

### GUI

In the Tracks tab, enable output:

- `to session files (json+xml)`

Then choose the export directory with `Browse...` if needed.
