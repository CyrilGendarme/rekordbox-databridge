"""
Quick diagnostic: print tables and key rows from master.db.

Run with:
    python output/diagnose_db.py
"""
import sys
import sqlite3
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from src.rekordbox_data_pooling.db_reader import _default_db_path

db_path = _default_db_path()
print(f"DB path : {db_path}")
print(f"Exists  : {db_path.exists()}\n")

if not db_path.exists():
    sys.exit(1)

uri = f"file:{db_path}?immutable=1"
conn = sqlite3.connect(uri, uri=True)
conn.row_factory = sqlite3.Row

# ── Table inventory ───────────────────────────────────────────────────────────
tables = [r[0] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
).fetchall()]
print(f"Tables ({len(tables)}):")
for t in tables:
    count = conn.execute(f"SELECT COUNT(*) FROM [{t}]").fetchone()[0]
    print(f"  {t:<45} {count:>6} rows")

# ── Per-table samples ─────────────────────────────────────────────────────────
SAMPLES = {
    "djmdSongHistory": "SELECT * FROM djmdSongHistory ORDER BY ID DESC LIMIT 5",
    "djmdMixerSession": "SELECT * FROM djmdMixerSession ORDER BY ID DESC LIMIT 5",
    "djmdContent (recent)": (
        "SELECT ID, Title, rb_local_usn, UpdatedAt "
        "FROM djmdContent ORDER BY rb_local_usn DESC LIMIT 5"
    ),
    "djmdHistory": "SELECT * FROM djmdHistory ORDER BY ID DESC LIMIT 5",
    "djmdHistoryCount": "SELECT * FROM djmdHistoryCount ORDER BY ID DESC LIMIT 5",
}

for label, sql in SAMPLES.items():
    print(f"\n--- {label} ---")
    try:
        rows = conn.execute(sql).fetchall()
        if rows:
            for r in rows:
                print(" ", dict(r))
        else:
            print("  (empty)")
    except sqlite3.OperationalError as e:
        print(f"  ERROR: {e}")

conn.close()
