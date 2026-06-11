"""
Tests for src/session_handlers.py structured session exports.
"""

import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from src.rekordbox_data_pooling.models import Session, TrackInfo, TrackState
from src.session_handlers import save_session_to_files


class TestSessionHandlers(unittest.TestCase):

    def test_save_session_to_files_writes_json_and_xml(self):
        session = Session(started_at=datetime(2026, 5, 26, 10, 15, 0))
        session.ended_at = datetime(2026, 5, 26, 11, 0, 0)
        tracks = [
            TrackInfo(
                track_id=123,
                title="Track A",
                artist="Artist A",
                state=TrackState.PLAYING,
                bpm=128.0,
                source_deck=1,
                cue_points=[{"position_ms": 1000}],
            ),
            TrackInfo(
                track_id=456,
                title="Track B",
                artist="Artist B",
                state=TrackState.LOADED,
            ),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            save_session_to_files(session, tracks, tmpdir)

            stem = f"session_{session.started_at.strftime('%Y%m%d_%H%M%S')}"
            json_path = Path(tmpdir) / f"{stem}.json"
            xml_path = Path(tmpdir) / f"{stem}.xml"

            self.assertTrue(json_path.exists())
            self.assertTrue(xml_path.exists())

            payload = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["session"]["track_count"], 2)
            self.assertEqual(payload["tracks"][0]["track_id"], 123)
            self.assertEqual(payload["tracks"][0]["state"], "playing")
            self.assertEqual(payload["tracks"][0]["cue_points"], [{"position_ms": 1000}])

            root = ET.parse(xml_path).getroot()
            self.assertEqual(root.tag, "session")
            self.assertEqual(root.attrib.get("track_count"), "2")

            track_nodes = root.findall("./tracks/track")
            self.assertEqual(len(track_nodes), 2)
            self.assertEqual(track_nodes[0].findtext("track_id"), "123")
            self.assertEqual(track_nodes[0].findtext("state"), "playing")


if __name__ == "__main__":
    unittest.main()
