"""Live diagnostic — run with: python output/diagnose_live.py"""
import sqlite3
import os

path = os.path.expandvars(r"%APPDATA%\Pioneer\rekordbox\master.db")
uri  = f"file:{path}?mode=ro"
print(f"Opening: {path}\n")

con = sqlite3.connect(uri, uri=True)
con.row_factory = sqlite3.Row

tables = [r[0] for r in con.execute(
    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
)]
print("=== TABLES ===")
for t in tables:
    print(f"  {t}")

print()

for tbl, col, order in [
    ("djmdSongHistory",  "ContentID",  "rowid DESC"),
    ("djmdMixerSession", "ContentID",  "StartTime DESC"),
    ("djmdContent",      "ID",         "rb_local_usn DESC"),
]:
    if tbl not in tables:
        print(f"{tbl}: NOT PRESENT")
        continue
    try:
        n    = con.execute(f"SELECT COUNT(*) n FROM {tbl}").fetchone()["n"]
        rows = con.execute(f"SELECT {col} FROM {tbl} ORDER BY {order} LIMIT 5").fetchall()
        ids  = [r[0] for r in rows]
        print(f"{tbl}: {n} rows  |  latest {col}s: {ids}")
    except Exception as e:
        print(f"{tbl}: ERROR — {e}")

# Show djmdContent columns
if "djmdContent" in tables:
    print()
    cols = [r[1] for r in con.execute("PRAGMA table_info(djmdContent)")]
    print(f"djmdContent columns ({len(cols)}): {cols}")
    has_usn = "rb_local_usn" in cols
    print(f"  has rb_local_usn: {has_usn}")
    if has_usn:
        rows = con.execute(
            "SELECT ID, Title, rb_local_usn FROM djmdContent ORDER BY rb_local_usn DESC LIMIT 5"
        ).fetchall()
        print("  Most recently touched tracks:")
        for r in rows:
            print(f"    id={r['ID']:6}  usn={r['rb_local_usn']}  title={r['Title']}")

# Check djmdSongHistory schema
if "djmdSongHistory" in tables:
    print()
    cols = [r[1] for r in con.execute("PRAGMA table_info(djmdSongHistory)")]
    print(f"djmdSongHistory columns: {cols}")
    rows = con.execute(
        "SELECT * FROM djmdSongHistory ORDER BY rowid DESC LIMIT 5"
    ).fetchall()
    print(f"  Last 5 rows:")
    for r in rows:
        print(f"    {dict(r)}")

con.close()
