import os
from pathlib import Path


def _find_rekordbox_exe() -> str:
    """REKORDBOX_EXE_PATH env var, else the newest installed 'rekordbox X.Y.Z' folder."""
    override = os.environ.get("REKORDBOX_EXE_PATH")
    if override:
        return override
    root = Path(r"C:\Program Files\rekordbox")
    candidates = sorted(
        root.glob("rekordbox */rekordbox.exe"),
        key=lambda p: [int(n) for n in p.parent.name.split()[-1].split(".") if n.isdigit()],
    )
    if candidates:
        return str(candidates[-1])
    return str(root / "rekordbox.exe")


REKORDBOX_EXE_PATH = _find_rekordbox_exe()
