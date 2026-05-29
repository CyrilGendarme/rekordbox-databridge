# Rekordbox DataBridge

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
