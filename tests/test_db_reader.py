# """
# Tests for src/db_reader.py — RekordboxDBReader and path helpers.

# Note: unit tests inject a plain sqlite3 in-memory connection as reader._conn,
# bypassing the SQLCipher connect() path entirely.  connect() itself is tested
# with a patched _sqlcipher so no real Rekordbox database is required.
# """
# import os
# import platform
# import sqlite3
# import unittest
# from pathlib import Path
# from unittest.mock import MagicMock, patch

# from src.rekordbox_data_pooling.db_reader import RekordboxDBReader, _default_db_path
# from src.rekordbox_data_pooling.models import TrackInfo

# # ── Schema helpers ─────────────────────────────────────────────────────────────
# # Mirror the actual Rekordbox 6 master.db column names.

# def _create_schema(conn: sqlite3.Connection):
#     """Create the minimal Rekordbox 6 schema in any sqlite3 connection."""
#     conn.executescript("""
#         CREATE TABLE IF NOT EXISTS djmdKey (
#             ID          TEXT PRIMARY KEY,
#             ScaleName   TEXT
#         );
#         CREATE TABLE IF NOT EXISTS djmdContent (
#             ID          INTEGER PRIMARY KEY,
#             Title       TEXT,
#             ArtistID    INTEGER,
#             AlbumID     INTEGER,
#             GenreID     INTEGER,
#             LabelID     INTEGER,
#             KeyID       TEXT REFERENCES djmdKey(ID),
#             Commnt      TEXT,
#             FolderPath  TEXT,
#             Length      INTEGER,
#             BPM         INTEGER,
#             Rating      INTEGER,
#             rb_local_usn INTEGER,
#             updated_at  TEXT
#         );
#         CREATE TABLE IF NOT EXISTS djmdArtist (ID INTEGER PRIMARY KEY, Name TEXT);
#         CREATE TABLE IF NOT EXISTS djmdAlbum  (ID INTEGER PRIMARY KEY, Name TEXT);
#         CREATE TABLE IF NOT EXISTS djmdGenre  (ID INTEGER PRIMARY KEY, Name TEXT);
#         CREATE TABLE IF NOT EXISTS djmdLabel  (ID INTEGER PRIMARY KEY, Name TEXT);
#         CREATE TABLE IF NOT EXISTS djmdCue (
#             ID          INTEGER PRIMARY KEY,
#             ContentID   INTEGER,
#             InMsec      INTEGER,
#             Color       INTEGER,
#             Kind        INTEGER
#         );
#         CREATE TABLE IF NOT EXISTS djmdSongHistory (
#             ID          TEXT PRIMARY KEY,
#             ContentID   INTEGER,
#             rb_local_usn INTEGER DEFAULT 0,
#             created_at  TEXT,
#             updated_at  TEXT
#         );
#     """)
#     conn.commit()


# def _make_reader_with_memory_db() -> RekordboxDBReader:
#     """Return a RekordboxDBReader whose _conn is an in-memory DB with the schema."""
#     reader = RekordboxDBReader.__new__(RekordboxDBReader)
#     reader.db_path = Path(":memory:")
#     conn = sqlite3.connect(":memory:")
#     conn.row_factory = sqlite3.Row
#     _create_schema(conn)
#     reader._conn = conn
#     return reader


# def _seed_track(conn: sqlite3.Connection,
#                 track_id=1, title="Song", artist_id=1, artist_name="DJ",
#                 album_id=1, album_name="Album", genre_id=1, genre_name="Techno",
#                 label_id=1, label_name="Label", key_id=None, key_name=None,
#                 comment="Cool", folder_path="/music/song.mp3",
#                 length=200, bpm=12800, rating=5):
#     conn.execute("INSERT OR REPLACE INTO djmdArtist VALUES (?, ?)", (artist_id, artist_name))
#     conn.execute("INSERT OR REPLACE INTO djmdAlbum  VALUES (?, ?)", (album_id,  album_name))
#     conn.execute("INSERT OR REPLACE INTO djmdGenre  VALUES (?, ?)", (genre_id,  genre_name))
#     conn.execute("INSERT OR REPLACE INTO djmdLabel  VALUES (?, ?)", (label_id,  label_name))
#     if key_id and key_name:
#         conn.execute("INSERT OR REPLACE INTO djmdKey VALUES (?, ?)", (key_id, key_name))
#     conn.execute("""
#         INSERT OR REPLACE INTO djmdContent
#         (ID, Title, ArtistID, AlbumID, GenreID, LabelID, KeyID, Commnt, FolderPath,
#          Length, BPM, Rating)
#         VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
#     """, (track_id, title, artist_id, album_id, genre_id, label_id,
#           key_id, comment, folder_path, length, bpm, rating))
#     conn.commit()


# # ── _default_db_path ───────────────────────────────────────────────────────────

# class TestDefaultDbPath(unittest.TestCase):

#     def test_windows_path(self):
#         with patch("platform.system", return_value="Windows"), \
#              patch.dict(os.environ, {"APPDATA": "C:\\Users\\Test\\AppData\\Roaming"}):
#             p = _default_db_path()
#         self.assertIn("Pioneer", str(p))
#         self.assertIn("rekordbox", str(p))
#         self.assertTrue(str(p).endswith("master.db"))

#     def test_darwin_path(self):
#         with patch("platform.system", return_value="Darwin"):
#             p = _default_db_path()
#         self.assertIn("Pioneer", str(p))
#         self.assertIn("rekordbox", str(p))
#         self.assertTrue(str(p).endswith("master.db"))

#     def test_linux_path(self):
#         with patch("platform.system", return_value="Linux"), \
#              patch("os.getlogin", return_value="testuser"):
#             p = _default_db_path()
#         self.assertTrue(str(p).endswith("master.db"))


# # ── RekordboxDBReader.connect ──────────────────────────────────────────────────

# def _make_mock_sqlcipher_conn():
#     """Return a mock connection that passes the connect() validation step."""
#     mock_conn = MagicMock()
#     # execute("SELECT count(*)...").fetchone() must succeed
#     mock_conn.execute.return_value.fetchone.return_value = (1,)
#     return mock_conn


# class TestConnect(unittest.TestCase):

#     def test_returns_false_when_db_missing(self):
#         reader = RekordboxDBReader("/nonexistent/path/master.db")
#         self.assertFalse(reader.connect())
#         self.assertIsNone(reader._conn)

#     def test_returns_true_with_valid_file(self):
#         mock_conn = _make_mock_sqlcipher_conn()
#         reader = RekordboxDBReader("/fake/master.db")
#         reader.db_path = MagicMock()
#         reader.db_path.exists.return_value = True
#         reader.db_path.__str__ = lambda _: "/fake/master.db"

#         with patch("src.db_reader._sqlcipher.connect", return_value=mock_conn):
#             result = reader.connect()

#         self.assertTrue(result)
#         self.assertIsNotNone(reader._conn)

#     def test_returns_false_on_exception(self):
#         reader = RekordboxDBReader("/fake/master.db")
#         reader.db_path = MagicMock()
#         reader.db_path.exists.return_value = True
#         reader.db_path.__str__ = lambda _: "/fake/master.db"

#         with patch("src.db_reader._sqlcipher.connect", side_effect=Exception("bad key")):
#             result = reader.connect()

#         self.assertFalse(result)
#         self.assertIsNone(reader._conn)

#     def test_disconnect_sets_conn_none(self):
#         mock_conn = _make_mock_sqlcipher_conn()
#         reader = RekordboxDBReader("/fake/master.db")
#         reader.db_path = MagicMock()
#         reader.db_path.exists.return_value = True
#         reader.db_path.__str__ = lambda _: "/fake/master.db"

#         with patch("src.db_reader._sqlcipher.connect", return_value=mock_conn):
#             reader.connect()
#         reader.disconnect()
#         self.assertIsNone(reader._conn)

#     def test_context_manager_auto_disconnect(self):
#         mock_conn = _make_mock_sqlcipher_conn()
#         reader = RekordboxDBReader("/fake/master.db")
#         reader.db_path = MagicMock()
#         reader.db_path.exists.return_value = True
#         reader.db_path.__str__ = lambda _: "/fake/master.db"

#         with patch("src.db_reader._sqlcipher.connect", return_value=mock_conn):
#             with reader:
#                 self.assertIsNotNone(reader._conn)
#         self.assertIsNone(reader._conn)


# # ── RekordboxDBReader.get_track_by_id ─────────────────────────────────────────

# class TestGetTrackById(unittest.TestCase):

#     def setUp(self):
#         self.reader = _make_reader_with_memory_db()

#     def tearDown(self):
#         self.reader.disconnect()

#     def test_returns_none_when_not_connected(self):
#         reader = RekordboxDBReader.__new__(RekordboxDBReader)
#         reader.db_path = Path(":memory:")
#         reader._conn = None
#         self.assertIsNone(reader.get_track_by_id(1))

#     def test_returns_none_for_unknown_track(self):
#         self.assertIsNone(self.reader.get_track_by_id(99))

#     def test_returns_track_info_for_known_track(self):
#         _seed_track(self.reader._conn, track_id=1, title="Test Song",
#                     artist_name="Daft Punk", bpm=12800)
#         track = self.reader.get_track_by_id(1)
#         self.assertIsNotNone(track)
#         self.assertIsInstance(track, TrackInfo)
#         self.assertEqual(track.track_id, 1)
#         self.assertEqual(track.title,    "Test Song")
#         self.assertEqual(track.artist,   "Daft Punk")

#     def test_bpm_divided_by_100(self):
#         _seed_track(self.reader._conn, track_id=2, bpm=13350)
#         track = self.reader.get_track_by_id(2)
#         self.assertAlmostEqual(track.bpm, 133.5)

#     def test_bpm_none_when_zero(self):
#         _seed_track(self.reader._conn, track_id=3, bpm=0)
#         track = self.reader.get_track_by_id(3)
#         self.assertIsNone(track.bpm)

#     def test_album_genre_label_mapped(self):
#         _seed_track(self.reader._conn, track_id=4,
#                     album_name="Homework", genre_name="House", label_name="Virgin")
#         track = self.reader.get_track_by_id(4)
#         self.assertEqual(track.album, "Homework")
#         self.assertEqual(track.genre, "House")
#         self.assertEqual(track.label, "Virgin")

#     def test_key_mapped_via_djmd_key(self):
#         _seed_track(self.reader._conn, track_id=5,
#                     key_id="key1", key_name="Am")
#         track = self.reader.get_track_by_id(5)
#         self.assertEqual(track.key, "Am")

#     def test_key_none_when_no_key(self):
#         _seed_track(self.reader._conn, track_id=6)  # no key_id
#         track = self.reader.get_track_by_id(6)
#         self.assertIsNone(track.key)

#     def test_history_rank_defaults_none(self):
#         _seed_track(self.reader._conn, track_id=8)
#         track = self.reader.get_track_by_id(8)
#         self.assertIsNone(track.history_rank)

#     def test_cue_points_included(self):
#         _seed_track(self.reader._conn, track_id=9)
#         self.reader._conn.execute(
#             "INSERT INTO djmdCue (ContentID, InMsec, Color, Kind) VALUES (9, 4000, 1, 1)"
#         )
#         self.reader._conn.execute(
#             "INSERT INTO djmdCue (ContentID, InMsec, Color, Kind) VALUES (9, 8000, 2, 0)"
#         )
#         self.reader._conn.commit()
#         track = self.reader.get_track_by_id(9)
#         self.assertEqual(len(track.cue_points), 2)
#         self.assertEqual(track.cue_points[0]["position_ms"], 4000)
#         self.assertEqual(track.cue_points[0]["color"],       1)
#         self.assertEqual(track.cue_points[1]["position_ms"], 8000)

#     def test_no_cue_points_gives_empty_list(self):
#         _seed_track(self.reader._conn, track_id=10)
#         track = self.reader.get_track_by_id(10)
#         self.assertEqual(track.cue_points, [])

#     def test_metadata_fields(self):
#         _seed_track(self.reader._conn, track_id=11,
#                     comment="Great track", folder_path="/usb/track.mp3",
#                     length=240, rating=4)
#         track = self.reader.get_track_by_id(11)
#         self.assertEqual(track.comment,     "Great track")
#         self.assertEqual(track.file_path,   "/usb/track.mp3")
#         self.assertEqual(track.duration_ms, 240)
#         self.assertEqual(track.rating,      4)


# # ── RekordboxDBReader.get_recent_history ──────────────────────────────────────

# class TestGetRecentHistory(unittest.TestCase):

#     def setUp(self):
#         self.reader = _make_reader_with_memory_db()

#     def tearDown(self):
#         self.reader.disconnect()

#     def test_returns_empty_when_not_connected(self):
#         reader = RekordboxDBReader.__new__(RekordboxDBReader)
#         reader._conn = None
#         self.assertEqual(reader.get_recent_history(), [])

#     def test_returns_history_from_djmd_song_history(self):
#         _seed_track(self.reader._conn, track_id=1)
#         self.reader._conn.execute(
#             "INSERT INTO djmdSongHistory (ID, ContentID, rb_local_usn, created_at) VALUES "
#             "('uuid1', 1, 10, '2025-01-01 12:00:00')"
#         )
#         self.reader._conn.commit()
#         result = self.reader.get_recent_history(limit=4)
#         self.assertEqual(len(result), 1)
#         self.assertEqual(result[0]["content_id"], 1)

#     def test_returns_empty_when_no_history_rows(self):
#         result = self.reader.get_recent_history(limit=4)
#         self.assertEqual(result, [])

#     def test_limit_respected(self):
#         for i in range(1, 6):
#             _seed_track(self.reader._conn, track_id=i,
#                         artist_id=i, album_id=i, genre_id=i, label_id=i)
#             self.reader._conn.execute(
#                 "INSERT INTO djmdSongHistory (ID, ContentID, rb_local_usn, created_at) VALUES "
#                 f"('uuid{i}', {i}, {i*10}, '2025-01-0{i} 12:00:00')"
#             )
#         self.reader._conn.commit()
#         result = self.reader.get_recent_history(limit=3)
#         self.assertLessEqual(len(result), 3)

#     def test_most_recent_is_first(self):
#         """Track with highest rb_local_usn must appear at index 0."""
#         _seed_track(self.reader._conn, track_id=1)
#         _seed_track(self.reader._conn, track_id=2,
#                     artist_id=2, album_id=2, genre_id=2, label_id=2)
#         self.reader._conn.executemany(
#             "INSERT INTO djmdSongHistory (ID, ContentID, rb_local_usn) VALUES (?,?,?)",
#             [("u1", 1, 10), ("u2", 2, 99)]   # track 2 is newer
#         )
#         self.reader._conn.commit()
#         result = self.reader.get_recent_history(limit=4)
#         self.assertEqual(result[0]["content_id"], 2)   # highest usn first
#         self.assertEqual(result[1]["content_id"], 1)

#     def test_deduplicates_by_content_id(self):
#         """Same ContentID played twice — only one row in result."""
#         _seed_track(self.reader._conn, track_id=1)
#         self.reader._conn.executemany(
#             "INSERT INTO djmdSongHistory (ID, ContentID, rb_local_usn, created_at) VALUES (?,?,?,?)",
#             [("u1", 1, 10, "2025-01-01 10:00:00"), ("u2", 1, 20, "2025-01-02 10:00:00")]
#         )
#         self.reader._conn.commit()
#         result = self.reader.get_recent_history(limit=10)
#         content_ids = [r["content_id"] for r in result]
#         self.assertEqual(content_ids.count(1), 1)

#     def test_since_time_filters_out_older_tracks(self):
#         _seed_track(self.reader._conn, track_id=1)
#         _seed_track(
#             self.reader._conn,
#             track_id=2,
#             artist_id=2,
#             album_id=2,
#             genre_id=2,
#             label_id=2,
#         )
#         self.reader._conn.executemany(
#             "INSERT INTO djmdSongHistory (ID, ContentID, created_at) VALUES (?,?,?)",
#             [
#                 ("u1", 1, "2025-01-01 11:59:59"),
#                 ("u2", 2, "2025-01-01 12:00:01"),
#             ],
#         )
#         self.reader._conn.commit()
#         result = self.reader.get_recent_history(
#             limit=10,
#             since_time="2025-01-01 12:00:00",
#         )
#         self.assertEqual([r["content_id"] for r in result], [2])


# # ── RekordboxDBReader.get_history_watermark ──────────────────────────────

# class TestGetHistoryWatermark(unittest.TestCase):

#     def setUp(self):
#         self.reader = _make_reader_with_memory_db()

#     def tearDown(self):
#         self.reader.disconnect()

#     def test_returns_zero_when_not_connected(self):
#         reader = RekordboxDBReader.__new__(RekordboxDBReader)
#         reader._conn = None
#         self.assertEqual(reader.get_history_watermark(), "")

#     def test_returns_zero_when_table_empty(self):
#         self.assertEqual(self.reader.get_history_watermark(), "")

#     def test_returns_max_created_at(self):
#         self.reader._conn.executemany(
#             "INSERT INTO djmdSongHistory (ID, ContentID, created_at) VALUES (?,?,?)",
#             [("u1", 1, "2025-01-01 10:00:00"),
#              ("u2", 2, "2025-03-04 14:00:00"),
#              ("u3", 3, "2025-06-15 08:30:00")]
#         )
#         self.reader._conn.commit()
#         self.assertEqual(self.reader.get_history_watermark(), "2025-06-15 08:30:00")

#     def test_advances_after_new_row_inserted(self):
#         self.reader._conn.execute(
#             "INSERT INTO djmdSongHistory (ID, ContentID, created_at) VALUES ('u1', 1, '2025-01-01 12:00:00')"
#         )
#         self.reader._conn.commit()
#         before = self.reader.get_history_watermark()

#         self.reader._conn.execute(
#             "INSERT INTO djmdSongHistory (ID, ContentID, created_at) VALUES ('u2', 2, '2025-01-02 12:00:00')"
#         )
#         self.reader._conn.commit()
#         after = self.reader.get_history_watermark()

#         self.assertGreater(after, before)
#         self.assertEqual(after, "2025-01-02 12:00:00")

# # ── RekordboxDBReader.search_tracks ───────────────────────────────────────────

# class TestSearchTracks(unittest.TestCase):

#     def setUp(self):
#         self.reader = _make_reader_with_memory_db()
#         _seed_track(self.reader._conn, track_id=1, title="Around The World",
#                     artist_name="Daft Punk")
#         _seed_track(self.reader._conn, track_id=2, title="One More Time",
#                     artist_name="Daft Punk", artist_id=1)
#         _seed_track(self.reader._conn, track_id=3, title="Blue Monday",
#                     artist_name="New Order", artist_id=2)

#     def tearDown(self):
#         self.reader.disconnect()

#     def test_returns_empty_when_not_connected(self):
#         reader = RekordboxDBReader.__new__(RekordboxDBReader)
#         reader._conn = None
#         self.assertEqual(reader.search_tracks("anything"), [])

#     def test_title_match(self):
#         results = self.reader.search_tracks("Around")
#         self.assertEqual(len(results), 1)
#         self.assertEqual(results[0].title, "Around The World")

#     def test_artist_match(self):
#         results = self.reader.search_tracks("Daft Punk")
#         titles = {t.title for t in results}
#         self.assertIn("Around The World", titles)
#         self.assertIn("One More Time",    titles)

#     def test_no_match_returns_empty(self):
#         results = self.reader.search_tracks("xyzzy_no_match")
#         self.assertEqual(results, [])

#     def test_case_insensitive_partial_match(self):
#         results = self.reader.search_tracks("monday")
#         self.assertEqual(len(results), 1)
#         self.assertEqual(results[0].title, "Blue Monday")

#     def test_limit_respected(self):
#         results = self.reader.search_tracks("", limit=1)
#         self.assertLessEqual(len(results), 1)


# if __name__ == "__main__":
#     unittest.main()
