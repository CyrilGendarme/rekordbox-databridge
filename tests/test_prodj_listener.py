"""
Tests for src/prodj_listener.py — DB-polling history listener.
"""
from datetime import datetime
import unittest
from unittest.mock import MagicMock

from src.models import Session, TrackInfo, TrackState
from src.prodj_listener import ProDJLinkListener


# ── Helpers ────────────────────────────────────────────────────────────────────

def _make_listener(db_reader=None) -> ProDJLinkListener:
    return ProDJLinkListener(db_reader=db_reader)


def _fake_db(history: list, tracks: dict, watermark: str = "2025-01-01 12:00:00") -> MagicMock:
    """
    history   : list of {content_id, ...}
    tracks    : {content_id: TrackInfo}
    watermark : value returned by get_history_watermark()
    """
    db = MagicMock()
    db.get_recent_history.return_value = history
    db.get_history_watermark.return_value = watermark
    db.get_latest_mixer_session.return_value = None
    db.get_track_by_id.side_effect = lambda cid: tracks.get(cid)
    return db


def _history_entry(content_id: int) -> dict:
    return {"content_id": content_id, "start_time": "2024-01-01", "play_time": 120}


def _track(content_id: int, rank: int = 1, title: str = "Track") -> TrackInfo:
    return TrackInfo(history_rank=rank, track_id=content_id, title=title)


# ── __init__ ───────────────────────────────────────────────────────────────────

class TestInit(unittest.TestCase):

    def test_players_empty_on_init(self):
        self.assertEqual(_make_listener()._players, {})

    def test_db_only_is_true(self):
        self.assertTrue(_make_listener().db_only)

    def test_last_watermark_is_empty_string_on_init(self):
        self.assertEqual(_make_listener()._last_watermark, "")

    def test_on_track_update_none_by_default(self):
        self.assertIsNone(_make_listener().on_track_update)

    def test_accepts_on_track_update_callback(self):
        cb = MagicMock()
        self.assertIs(ProDJLinkListener(on_track_update=cb).on_track_update, cb)

    def test_db_reader_stored(self):
        db = MagicMock()
        self.assertIs(_make_listener(db_reader=db)._db_reader, db)


# ── active_players ─────────────────────────────────────────────────────────────

class TestActivePlayers(unittest.TestCase):

    def test_empty_when_no_players(self):
        self.assertEqual(_make_listener().active_players, {})

    def test_returns_dict_copy(self):
        l = _make_listener()
        l._players = {1: _track(10)}
        copy = l.active_players
        copy[2] = _track(20, rank=2)
        self.assertNotIn(2, l._players)

    def test_reflects_current_players(self):
        l = _make_listener()
        t = _track(10, rank=1)
        l._players = {1: t}
        self.assertIs(l.active_players[1], t)


# ── start / stop ───────────────────────────────────────────────────────────────

class TestStartStop(unittest.TestCase):

    def test_start_spawns_daemon_thread(self):
        l = _make_listener()
        l.start()
        self.assertIsNotNone(l._thread)
        self.assertTrue(l._thread.daemon)
        l.stop()

    def test_stop_sets_stop_event(self):
        l = _make_listener()
        l.start()
        l.stop()
        self.assertTrue(l._stop_event.is_set())

    def test_start_clears_stop_event(self):
        l = _make_listener()
        l._stop_event.set()
        l.start()
        self.assertFalse(l._stop_event.is_set())
        l.stop()


# ── _poll_once — null safety ───────────────────────────────────────────────────

class TestPollOnceNullSafety(unittest.TestCase):

    def test_no_db_does_nothing(self):
        l = _make_listener(db_reader=None)
        l._poll_once()
        self.assertEqual(l._players, {})

    def test_empty_history_does_nothing(self):
        l = _make_listener(db_reader=_fake_db([], {}))
        l._poll_once()
        self.assertEqual(l._players, {})

    def test_entry_with_none_content_id_skipped(self):
        db = _fake_db([{"content_id": None, "start_time": None, "play_time": None}], {})
        l  = _make_listener(db_reader=db)
        l._poll_once()
        self.assertEqual(l._players, {})

    def test_entry_with_unknown_track_id_skipped(self):
        """get_track_by_id returning None must not crash; entry is skipped."""
        l = _make_listener(db_reader=_fake_db([_history_entry(99)], {}))
        l._poll_once()
        self.assertEqual(l._players, {})


# ── _poll_once — change detection ─────────────────────────────────────────────

class TestPollOnceChangeDetection(unittest.TestCase):

    def test_no_update_when_watermark_unchanged(self):
        t  = _track(10)
        db = _fake_db([_history_entry(10)], {10: t}, watermark=100)
        l  = _make_listener(db_reader=db)
        cb = MagicMock()
        l.on_track_update = cb

        l._poll_once()      # first call — fires (watermark 100 > -1)
        cb.reset_mock()
        l._poll_once()      # same watermark — must NOT fire
        cb.assert_not_called()

    def test_update_fired_when_watermark_advances(self):
        t1 = _track(10); t2 = _track(20)
        db = _fake_db([_history_entry(10)], {10: t1}, watermark="2025-01-01 12:00:00")
        l  = _make_listener(db_reader=db)
        cb = MagicMock()
        l.on_track_update = cb

        l._poll_once()
        cb.reset_mock()

        db.get_history_watermark.return_value = "2025-01-01 12:00:01"
        db.get_recent_history.return_value = [_history_entry(20)]
        db.get_track_by_id.side_effect = lambda cid: {20: t2}.get(cid)
        l._poll_once()
        cb.assert_called_once()

    def test_watermark_stored_after_first_poll(self):
        t  = _track(42)
        db = _fake_db([_history_entry(42)], {42: t}, watermark="2025-03-04 13:55:00")
        l  = _make_listener(db_reader=db)
        l._poll_once()
        self.assertEqual(l._last_watermark, "2025-03-04 13:55:00")

    def test_watermark_updated_when_history_changes(self):
        t1 = _track(10); t2 = _track(20)
        db = _fake_db([_history_entry(10)], {10: t1}, watermark="2025-01-01 12:00:00")
        l  = _make_listener(db_reader=db)
        l._poll_once()
        self.assertEqual(l._last_watermark, "2025-01-01 12:00:00")

        db.get_history_watermark.return_value = "2025-01-01 13:00:00"
        db.get_recent_history.return_value = [_history_entry(20), _history_entry(10)]
        db.get_track_by_id.side_effect = lambda cid: {10: t1, 20: t2}.get(cid)
        l._poll_once()
        self.assertEqual(l._last_watermark, "2025-01-01 13:00:00")


# ── _poll_once — players dict ──────────────────────────────────────────────────

class TestPollOncePlayers(unittest.TestCase):

    def test_rank_1_is_most_recent(self):
        t10 = _track(10, title="First"); t20 = _track(20, title="Second")
        db  = _fake_db([_history_entry(10), _history_entry(20)], {10: t10, 20: t20})
        l   = _make_listener(db_reader=db)
        l._poll_once()
        self.assertEqual(l._players[1].track_id, 10)
        self.assertEqual(l._players[2].track_id, 20)

    def test_history_rank_matches_rank(self):
        entries = [_history_entry(i) for i in (1, 2, 3)]
        tracks = {i: TrackInfo(track_id=i) for i in (1, 2, 3)}
        db = _fake_db(entries, tracks)
        l  = _make_listener(db_reader=db)
        l._poll_once()
        for rank in (1, 2, 3):
            self.assertEqual(l._players[rank].history_rank, rank)

    def test_track_state_forced_to_loaded(self):
        t = TrackInfo(track_id=5, state=TrackState.PLAYING)
        db = _fake_db([_history_entry(5)], {5: t})
        l  = _make_listener(db_reader=db)
        l._poll_once()
        self.assertEqual(l._players[1].state, TrackState.LOADED)

    def test_multiple_entries_all_stored(self):
        entries = [_history_entry(i) for i in (1, 2, 3, 4)]
        tracks  = {i: _track(i) for i in (1, 2, 3, 4)}
        db = _fake_db(entries, tracks)
        l  = _make_listener(db_reader=db)
        l._poll_once()
        self.assertEqual(set(l._players.keys()), {1, 2, 3, 4})

    def test_players_replaced_on_history_change(self):
        t1 = _track(10); t2 = _track(20)
        db = _fake_db([_history_entry(10)], {10: t1})
        l  = _make_listener(db_reader=db)
        l._poll_once()

        db.get_recent_history.return_value = [_history_entry(20)]
        db.get_history_watermark.return_value = "2025-01-01 13:00:00"  # advance so second poll fires
        db.get_track_by_id.side_effect = lambda cid: {20: t2}.get(cid)
        l._poll_once()
        self.assertEqual(l._players[1].track_id, 20)
        self.assertEqual(len(l._players), 1)

    def test_session_passes_since_time_to_db(self):
        t = _track(10)
        db = _fake_db([_history_entry(10)], {10: t})
        session = Session(started_at=datetime(2025, 1, 1, 12, 0, 0))
        l = ProDJLinkListener(db_reader=db, session=session)
        l._poll_once()
        db.get_recent_history.assert_called_once_with(
            limit=4, since_time=session.since_sql_for_db()
        )

    def test_session_filters_entries_before_start(self):
        old_entry = {
            "content_id": 10,
            "start_time": "2024-01-01 00:00:00",
            "play_time": 120,
        }
        new_entry = {
            "content_id": 20,
            "start_time": "2025-01-01 13:00:00",
            "play_time": 120,
        }
        db = _fake_db([new_entry, old_entry], {10: _track(10), 20: _track(20)})
        session = Session(started_at=datetime(2025, 1, 1, 12, 0, 0))
        l = ProDJLinkListener(db_reader=db, session=session)
        l._poll_once()
        self.assertEqual(len(l._players), 1)
        self.assertEqual(l._players[1].track_id, 20)


class TestMixerSessionProbe(unittest.TestCase):

    def test_first_observed_active_state_does_not_fire_started(self):
        db = _fake_db([], {})
        db.get_latest_mixer_session.return_value = {"probe_rowid": 1, "EndTime": None}
        l = _make_listener(db_reader=db)
        l.on_recording_started = MagicMock()
        l._poll_once()
        l.on_recording_started.assert_not_called()

    def test_started_callback_fires_when_recording_activates(self):
        db = _fake_db([], {})
        l = _make_listener(db_reader=db)
        l.on_recording_started = MagicMock()

        db.get_latest_mixer_session.return_value = {
            "probe_rowid": 1,
            "EndTime": "2025-01-01 11:00:00",
        }
        l._poll_once()

        db.get_latest_mixer_session.return_value = {"probe_rowid": 2, "EndTime": None}
        l._poll_once()

        l.on_recording_started.assert_called_once_with(
            {"probe_rowid": 2, "EndTime": None}
        )

    def test_stopped_callback_fires_when_recording_deactivates(self):
        db = _fake_db([], {})
        l = _make_listener(db_reader=db)
        l.on_recording_stopped = MagicMock()

        db.get_latest_mixer_session.return_value = {"probe_rowid": 1, "EndTime": None}
        l._poll_once()

        db.get_latest_mixer_session.return_value = {
            "probe_rowid": 2,
            "EndTime": "2025-01-01 11:30:00",
        }
        l._poll_once()

        l.on_recording_stopped.assert_called_once_with(
            {"probe_rowid": 2, "EndTime": "2025-01-01 11:30:00"}
        )


# ── _poll_once — callback ──────────────────────────────────────────────────────

class TestPollOnceCallback(unittest.TestCase):

    def test_callback_receives_track_info(self):
        t  = _track(10, rank=1, title="Latest")
        db = _fake_db([_history_entry(10)], {10: t})
        l  = _make_listener(db_reader=db)
        cb = MagicMock()
        l.on_track_update = cb
        l._poll_once()
        cb.assert_called_once()
        self.assertIsInstance(cb.call_args[0][0], TrackInfo)

    def test_callback_receives_rank1_track(self):
        t10 = _track(10, title="Most Recent"); t20 = _track(20, title="Older")
        db  = _fake_db([_history_entry(10), _history_entry(20)], {10: t10, 20: t20})
        l   = _make_listener(db_reader=db)
        cb  = MagicMock()
        l.on_track_update = cb
        l._poll_once()
        self.assertEqual(cb.call_args[0][0].track_id, 10)

    def test_none_callback_does_not_raise(self):
        t  = _track(10)
        db = _fake_db([_history_entry(10)], {10: t})
        l  = _make_listener(db_reader=db)
        l.on_track_update = None
        l._poll_once()   # must not raise

    def test_callback_not_called_on_empty_history(self):
        db = _fake_db([], {})
        l  = _make_listener(db_reader=db)
        cb = MagicMock()
        l.on_track_update = cb
        l._poll_once()
        cb.assert_not_called()

    def test_callback_not_called_on_unchanged_history(self):
        t  = _track(10)
        db = _fake_db([_history_entry(10)], {10: t})
        l  = _make_listener(db_reader=db)
        cb = MagicMock()
        l.on_track_update = cb
        l._poll_once()
        cb.reset_mock()
        l._poll_once()
        cb.assert_not_called()


# ── _poll_loop error resilience ────────────────────────────────────────────────

class TestPollLoopResilience(unittest.TestCase):

    def test_exception_in_poll_once_does_not_crash_loop(self):
        """If _poll_once raises, the loop must continue and not propagate."""
        l = _make_listener()
        call_count = [0]

        def bad_poll():
            call_count[0] += 1
            if call_count[0] == 1:
                raise RuntimeError("simulated DB error")
            l._stop_event.set()   # stop after second call

        l._poll_once = bad_poll
        l._poll_loop()
        self.assertEqual(call_count[0], 2)


if __name__ == "__main__":
    unittest.main()
