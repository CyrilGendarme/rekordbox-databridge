"""
Tests for src/bridge.py — RekordboxBridge orchestration and callbacks.
"""
import unittest
from unittest.mock import MagicMock, patch, call

from src.rekordbox_data_pooling.bridge import RekordboxBridge
from src.rekordbox_data_pooling.models import TrackInfo, TrackState

# ── Helpers ────────────────────────────────────────────────────────────────────


def _track(
    rank=1,
    track_id=10,
    state=TrackState.LOADED,
    is_master=False,
    is_on_air=False,
    bpm=128.0,
    pitch=0.0,
    position_ms=0,
):
    return TrackInfo(
        history_rank=rank,
        track_id=track_id,
        state=state,
        is_master=is_master,
        is_on_air=is_on_air,
        bpm=bpm,
        pitch=pitch,
        position_ms=position_ms,
    )


def _make_bridge():
    """Return a RekordboxBridge with DB dependency mocked."""

    with patch("src.rekordbox_data_pooling.bridge.RekordboxDBReader"):
        bridge = RekordboxBridge()
    # Expose the _db mock's get_track_by_id; default: return None (no DB)
    bridge._db.get_track_by_id.return_value = None
    return bridge


# ── on_track_change ────────────────────────────────────────────────────────────

class TestOnTrackChange(unittest.TestCase):

    def test_fires_every_update(self):
        bridge = _make_bridge()
        cb = MagicMock()
        bridge.on_track_change = cb
        t = _track()
        bridge._on_network_update(t)
        bridge._on_network_update(t)
        self.assertEqual(cb.call_count, 2)

    def test_not_fired_when_callback_none(self):
        bridge = _make_bridge()
        bridge.on_track_change = None
        # Must not raise
        bridge._on_network_update(_track())


# ── on_track_loaded ────────────────────────────────────────────────────────────

class TestOnTrackLoaded(unittest.TestCase):

    def test_fires_on_new_track_id(self):
        bridge = _make_bridge()
        cb = MagicMock()
        bridge.on_track_loaded = cb
        bridge._on_network_update(_track(track_id=10))
        cb.assert_called_once()
        self.assertEqual(cb.call_args[0][0].track_id, 10)

    def test_does_not_fire_again_for_same_track_id(self):
        bridge = _make_bridge()
        cb = MagicMock()
        bridge.on_track_loaded = cb
        t = _track(track_id=10)
        bridge._on_network_update(t)
        bridge._on_network_update(t)   # same track_id
        cb.assert_called_once()

    def test_fires_again_when_track_id_changes(self):
        bridge = _make_bridge()
        cb = MagicMock()
        bridge.on_track_loaded = cb
        bridge._on_network_update(_track(track_id=10))
        bridge._on_network_update(_track(track_id=20))   # new track
        self.assertEqual(cb.call_count, 2)

    def test_does_not_fire_with_no_track_id(self):
        bridge = _make_bridge()
        cb = MagicMock()
        bridge.on_track_loaded = cb
        bridge._on_network_update(_track(track_id=None))
        cb.assert_not_called()


# ── on_track_playing ───────────────────────────────────────────────────────────

class TestOnTrackPlaying(unittest.TestCase):

    def test_fires_on_transition_to_playing(self):
        bridge = _make_bridge()
        cb = MagicMock()
        bridge.on_track_playing = cb
        # First update: LOADED (not playing, but state changes from None)
        bridge._on_network_update(_track(state=TrackState.LOADED))
        # Second: PLAYING → fires
        bridge._on_network_update(_track(state=TrackState.PLAYING))
        cb.assert_called_once()

    def test_does_not_fire_when_already_playing(self):
        bridge = _make_bridge()
        cb = MagicMock()
        bridge.on_track_playing = cb
        bridge._on_network_update(_track(state=TrackState.PLAYING))
        cb.reset_mock()
        bridge._on_network_update(_track(state=TrackState.PLAYING))
        cb.assert_not_called()

    def test_does_not_fire_for_paused_state(self):
        bridge = _make_bridge()
        cb = MagicMock()
        bridge.on_track_playing = cb
        bridge._on_network_update(_track(state=TrackState.PAUSED))
        cb.assert_not_called()

    def test_fires_again_after_pause_resume(self):
        bridge = _make_bridge()
        cb = MagicMock()
        bridge.on_track_playing = cb
        bridge._on_network_update(_track(state=TrackState.PLAYING))
        bridge._on_network_update(_track(state=TrackState.PAUSED))
        bridge._on_network_update(_track(state=TrackState.PLAYING))
        self.assertEqual(cb.call_count, 2)


# ── on_master_change ───────────────────────────────────────────────────────────

class TestOnMasterChange(unittest.TestCase):

    def test_fires_when_master_and_state_changes(self):
        bridge = _make_bridge()
        cb = MagicMock()
        bridge.on_master_change = cb
        # state change: None → PLAYING, is_master=True
        bridge._on_network_update(_track(state=TrackState.PLAYING, is_master=True))
        cb.assert_called_once()

    def test_does_not_fire_when_not_master(self):
        bridge = _make_bridge()
        cb = MagicMock()
        bridge.on_master_change = cb
        bridge._on_network_update(_track(state=TrackState.PLAYING, is_master=False))
        cb.assert_not_called()

    def test_does_not_fire_when_state_unchanged(self):
        bridge = _make_bridge()
        cb = MagicMock()
        bridge.on_master_change = cb
        bridge._on_network_update(_track(state=TrackState.PLAYING, is_master=True))
        cb.reset_mock()
        # Same state again — no state change, no fire
        bridge._on_network_update(_track(state=TrackState.PLAYING, is_master=True))
        cb.assert_not_called()


# ── DB enrichment ──────────────────────────────────────────────────────────────

class TestDbEnrichment(unittest.TestCase):

    def test_db_called_on_new_track_id(self):
        bridge = _make_bridge()
        bridge._on_network_update(_track(rank=1, track_id=42))
        bridge._db.get_track_by_id.assert_called_once_with(42)

    def test_db_not_called_for_same_track_id(self):
        bridge = _make_bridge()
        bridge._on_network_update(_track(track_id=42))
        bridge._db.get_track_by_id.reset_mock()
        bridge._on_network_update(_track(track_id=42))   # same track
        bridge._db.get_track_by_id.assert_not_called()

    def test_live_state_merged_into_enriched_track(self):
        """When DB returns enriched metadata, live playback fields are applied."""
        bridge = _make_bridge()
        enriched = TrackInfo(
            history_rank=1,
            track_id=42,
            title="Enriched Title",
            artist="DB Artist",
            state=TrackState.LOADED,  # will be overwritten
        )
        bridge._db.get_track_by_id.return_value = enriched

        live = _track(track_id=42, state=TrackState.PLAYING,
                      bpm=135.0, pitch=2.5, is_master=True,
                      is_on_air=True, position_ms=12000)
        live.last_played_at = "2025-01-01 12:34:56"
        bridge.on_track_loaded = MagicMock()
        bridge._on_network_update(live)

        # on_track_loaded receives the enriched+merged track
        delivered = bridge.on_track_loaded.call_args[0][0]
        self.assertEqual(delivered.title,       "Enriched Title")
        self.assertEqual(delivered.state,       TrackState.PLAYING)
        self.assertAlmostEqual(delivered.bpm,   135.0)
        self.assertAlmostEqual(delivered.pitch, 2.5)
        self.assertTrue(delivered.is_master)
        self.assertTrue(delivered.is_on_air)
        self.assertEqual(delivered.position_ms, 12000)
        self.assertEqual(delivered.last_played_at, "2025-01-01 12:34:56")

    def test_no_enrichment_when_db_returns_none(self):
        """When DB has no data, the original track goes through unchanged."""
        bridge = _make_bridge()
        bridge._db.get_track_by_id.return_value = None
        cb = MagicMock()
        bridge.on_track_loaded = cb
        t = _track(track_id=99)
        bridge._on_network_update(t)
        delivered = cb.call_args[0][0]
        # Live network tracks carry no title — title must still be None
        self.assertIsNone(delivered.title)


# ── master_player ──────────────────────────────────────────────────────────────

class TestMasterPlayer(unittest.TestCase):

    def test_returns_master_track(self):
        bridge = _make_bridge()
        master = TrackInfo(history_rank=1, is_master=True)
        slave = TrackInfo(history_rank=2, is_master=False)
        bridge._pdj.active_players = {1: master, 2: slave}
        self.assertIs(bridge.master_player, master)

    def test_returns_none_when_no_master(self):
        bridge = _make_bridge()
        bridge._pdj.active_players = {
            1: TrackInfo(history_rank=1, is_master=False),
            2: TrackInfo(history_rank=2, is_master=False),
        }
        self.assertIsNone(bridge.master_player)

    def test_returns_none_when_no_players(self):
        bridge = _make_bridge()
        bridge._pdj.active_players = {}
        self.assertIsNone(bridge.master_player)


# ── active_players ─────────────────────────────────────────────────────────────

class TestActivePlayers(unittest.TestCase):

    def test_delegates_to_listener(self):
        bridge = _make_bridge()
        expected = {1: TrackInfo(history_rank=1), 2: TrackInfo(history_rank=2)}
        bridge._pdj.active_players = expected
        self.assertEqual(bridge.active_players, expected)


# ── lifecycle / context manager ────────────────────────────────────────────────

class TestLifecycle(unittest.TestCase):

    def test_start_calls_db_connect_and_starts_polling(self):
        bridge = _make_bridge()
        bridge._db.connect.return_value = True
        bridge.start()
        self.assertGreaterEqual(bridge._db.connect.call_count, 1)
        self.assertIsNotNone(bridge._thread)
        self.assertTrue(bridge._thread.daemon)
        bridge.stop()

    def test_stop_sets_stop_event_and_disconnects_db(self):
        bridge = _make_bridge()
        bridge.start()
        bridge.stop()
        self.assertTrue(bridge._stop_event.is_set())
        self.assertGreaterEqual(bridge._db.disconnect.call_count, 1)

    def test_context_manager_calls_start_and_stop(self):
        bridge = _make_bridge()
        bridge._db.connect.return_value = True
        with bridge:
            self.assertIsNotNone(bridge._thread)
        self.assertGreaterEqual(bridge._db.disconnect.call_count, 1)

    def test_start_without_db_does_not_raise(self):
        bridge = _make_bridge()
        bridge._db.connect.return_value = False   # DB missing
        try:
            bridge.start()
        except Exception as exc:
            self.fail(f"start() raised unexpectedly: {exc}")


class TestRecordingCallbacks(unittest.TestCase):

    def test_recording_started_forwarded_from_listener(self):
        bridge = _make_bridge()
        cb = MagicMock()
        bridge.on_recording_started = cb

        payload = {"probe_rowid": 1, "EndTime": None}
        bridge._on_recording_started(payload)

        cb.assert_called_once_with(payload)

    def test_recording_stopped_forwarded_from_listener(self):
        bridge = _make_bridge()
        cb = MagicMock()
        bridge.on_recording_stopped = cb

        payload = {"probe_rowid": 2, "EndTime": "2025-01-01 11:30:00"}
        bridge._on_recording_stopped(payload)

        cb.assert_called_once_with(payload)


if __name__ == "__main__":
    unittest.main()
