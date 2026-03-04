"""Inspect djmdSongHistory directly — run once to diagnose query issues."""
import os
from sqlcipher3 import dbapi2 as sql  # type: ignore

DB_PATH = os.path.join(os.environ["APPDATA"], "Pioneer", "rekordbox", "master.db")
KEY     = "402fd482c38817c35ffa8ffb8c7d93143b749e7d315df7a81732a1ff43608497"

conn = sql.connect(DB_PATH)
conn.execute(f"PRAGMA key='{KEY}'")
conn.row_factory = sql.Row

# ── 1. Full schema ─────────────────────────────────────────────────────────
print("=== djmdSongHistory columns ===")
for r in conn.execute("PRAGMA table_info(djmdSongHistory)").fetchall():
    print(f"  {r['cid']:>2}  {r['name']:<20}  {r['type']}")

# ── 2. Total row count ─────────────────────────────────────────────────────
count = conn.execute("SELECT COUNT(*) FROM djmdSongHistory").fetchone()[0]
print(f"\nTotal rows: {count}")

# ── 3. Last 15 rows by rowid (true write order, unaffected by timestamps) ──
print("\n=== Last 15 rows by rowid (true insertion order) ===")
for r in conn.execute(
    "SELECT rowid, * FROM djmdSongHistory ORDER BY rowid DESC LIMIT 15"
).fetchall():
    d = dict(r)
    print(f"  rowid={d.pop('rowid')}  {d}")

# ── 4. What the current HISTORY_QUERY actually returns ─────────────────────
print("\n=== Current HISTORY_QUERY result (GROUP BY ContentID, ORDER BY MAX created_at) ===")
for r in conn.execute("""
    SELECT   ContentID,
             MAX(created_at)  AS StartTime,
             MAX(rowid)       AS MaxRowid
    FROM     djmdSongHistory
    GROUP BY ContentID
    ORDER BY MAX(created_at) DESC
    LIMIT    10
""").fetchall():
    print(f"  {dict(r)}")

# ── 5. Alternative: order by rowid instead of created_at ───────────────────
print("\n=== Alternative: GROUP BY ContentID, ORDER BY MAX(rowid) ===")
for r in conn.execute("""
    SELECT   ContentID,
             MAX(created_at)  AS StartTime,
             MAX(rowid)       AS MaxRowid
    FROM     djmdSongHistory
    GROUP BY ContentID
    ORDER BY MAX(rowid) DESC
    LIMIT    10
""").fetchall():
    print(f"  {dict(r)}")

# ── 6. Check if there's a HistoryID / playlist structure ───────────────────
print("\n=== djmdHistory table (if exists) ===")
try:
    for r in conn.execute("SELECT * FROM djmdHistory ORDER BY rowid DESC LIMIT 5").fetchall():
        print(f"  {dict(r)}")
    print("  (schema:)")
    for r in conn.execute("PRAGMA table_info(djmdHistory)").fetchall():
        print(f"    {r['cid']:>2}  {r['name']:<20}  {r['type']}")
except Exception as e:
    print(f"  {e}")

conn.close()
