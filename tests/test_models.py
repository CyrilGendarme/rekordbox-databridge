"""
Tests for src/models.py — TrackState enum and TrackInfo dataclass.
"""
from datetime import datetime
import unittest
from src.rekordbox_data_pooling.models import Session, TrackInfo, TrackState

class TestTrackState(unittest.TestCase):

    def test_enum_values(self):
        self.assertEqual(TrackState.LOADED.value,  "loaded")
        self.assertEqual(TrackState.PLAYING.value, "playing")
        self.assertEqual(TrackState.PAUSED.value,  "paused")
        self.assertEqual(TrackState.CUED.value,    "cued")
        self.assertEqual(TrackState.EMPTY.value,   "empty")

    def test_five_members(self):
        self.assertEqual(len(TrackState), 5)

    def test_enum_identity(self):
        self.assertIs(TrackState("playing"), TrackState.PLAYING)


class TestTrackInfoDefaults(unittest.TestCase):

    def setUp(self):
        self.track = TrackInfo()

    def test_history_rank_defaults_none(self):
        self.assertIsNone(self.track.history_rank)

    def test_source_deck_defaults_none(self):
        self.assertIsNone(self.track.source_deck)

    def test_optional_fields_default_none(self):
        for attr in ("track_id", "title", "artist", "album", "genre",
                     "label", "comment", "file_path", "duration_ms",
                     "bpm", "key", "rating", "position_ms", "pitch"):
            with self.subTest(attr=attr):
                self.assertIsNone(getattr(self.track, attr))

    def test_state_defaults_to_empty(self):
        self.assertEqual(self.track.state, TrackState.EMPTY)

    def test_is_master_defaults_false(self):
        self.assertFalse(self.track.is_master)

    def test_is_on_air_defaults_false(self):
        self.assertFalse(self.track.is_on_air)

    def test_cue_points_defaults_to_empty_list(self):
        self.assertEqual(self.track.cue_points, [])

    def test_cue_points_not_shared_between_instances(self):
        """Each instance must have its own cue_points list (mutable default)."""
        a = TrackInfo()
        b = TrackInfo()
        a.cue_points.append({"position_ms": 1000})
        self.assertEqual(b.cue_points, [])


class TestTrackInfoStr(unittest.TestCase):

    def test_str_with_all_fields(self):
        t = TrackInfo(
            history_rank=2,
            title="Test Track",
            artist="Test Artist",
            state=TrackState.PLAYING,
            bpm=128.5,
        )
        s = str(t)
        self.assertIn("History #2", s)
        self.assertIn("Test Track",    s)
        self.assertIn("Test Artist",   s)
        self.assertIn("PLAYING",       s)
        self.assertIn("128.5",         s)

    def test_str_unknown_fallbacks(self):
        t = TrackInfo(state=TrackState.EMPTY)
        s = str(t)
        self.assertIn("Track", s)
        self.assertIn("Unknown", s)       # title fallback
        self.assertIn("Unknown", s)       # artist fallback
        self.assertIn("EMPTY",   s)
        self.assertIn("?",       s)       # bpm fallback

    def test_str_partial_fields(self):
        t = TrackInfo(title="Only Title", state=TrackState.PAUSED)
        s = str(t)
        self.assertIn("Only Title", s)
        self.assertIn("Unknown",    s)   # artist still unknown


class TestTrackInfoMutation(unittest.TestCase):

    def test_state_can_be_changed(self):
        t = TrackInfo(state=TrackState.LOADED)
        t.state = TrackState.PLAYING
        self.assertEqual(t.state, TrackState.PLAYING)

    def test_all_fields_assignable(self):
        t = TrackInfo()
        t.track_id    = 42
        t.title       = "Title"
        t.artist      = "Artist"
        t.album       = "Album"
        t.genre       = "Techno"
        t.bpm         = 130.0
        t.pitch       = -2.5
        t.is_master   = True
        t.is_on_air   = True
        t.position_ms = 12345
        self.assertEqual(t.track_id, 42)
        self.assertTrue(t.is_master)
        self.assertEqual(t.position_ms, 12345)


class TestSession(unittest.TestCase):

    def test_end_invokes_on_session_end_callback(self):
        called = {"ok": False, "count": 0}

        def cb(session, tracks):
            called["ok"] = True
            called["count"] = len(tracks)

        s = Session(started_at=datetime(2026, 1, 1, 12, 0, 0), on_session_end=cb)
        s.end([TrackInfo(track_id=1), TrackInfo(track_id=2)])

        self.assertTrue(called["ok"])
        self.assertEqual(called["count"], 2)
        self.assertIsNotNone(s.ended_at)


if __name__ == "__main__":
    unittest.main()
