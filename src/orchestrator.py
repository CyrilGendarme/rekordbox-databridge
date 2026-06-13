from collections import deque
from typing import Any
from rapidfuzz import fuzz

from src.rekordbox_data_pooling.state import TrackStateMachine
from src.rekordbox_capture_ocr.state import RerkordboxAppState
from src.virtual_midi_listener.state import MixerStateMirror


class Orchestrator:
    def __init__(self, dedup_size: int = 4):
        self.tracks_state_machine = TrackStateMachine()
        self.rekordbox_app_state = RerkordboxAppState()
        self.mixer_state_mirror = MixerStateMirror()

        # keeps last emitted (channel:track) keys
        self._last_emitted = deque(maxlen=dedup_size)

    def _best_track_match(self, ocr_title: str, tracks):
        """
        Return best TrackInfo match using fuzzy scoring.
        """
        best_score = 0
        best_track = None

        ocr_norm = self._normalize(ocr_title)

        for t in tracks:
            if not t.title:
                continue

            score = fuzz.ratio(ocr_norm, self._normalize(t.title))

            if score > best_score:
                best_score = score
                best_track = t

        # threshold to avoid garbage matches
        if best_score >= 75:
            return best_track

        return None

    def _track_key(self, channel: str, track_title: str | None) -> str:
        return f"{channel}:{self._normalize(track_title or '')}"

    def _is_seen(self, key: str) -> bool:
        return key in self._last_emitted

    def _mark_seen(self, key: str) -> None:
        self._last_emitted.append(key)

    # -------------------------
    # main pipeline
    # -------------------------

    def do_stuff(self) -> list[dict[str, Any]]:
        result = []

        mixer_values = self.mixer_state_mirror.normalized
        captures = self.rekordbox_app_state.stored_captures
        recent_tracks = self.tracks_state_machine.tracks

        for channel_name, (_, ocr_title) in captures.items():
            if not ocr_title:
                continue

            channel_id = channel_name.replace("channel_", "")
            value = mixer_values.get(channel_id, 0.0)

            # only active channels
            if value < 0.5:
                continue

            # fuzzy match (better than exact compare)
            matched_track = self._best_track_match(ocr_title, recent_tracks)

            key = self._track_key(channel_id, ocr_title)

            # dedupe
            if self._is_seen(key):
                continue

            result.append(
                {
                    "channel": channel_id,
                    "ocr_title": ocr_title,
                    "mixer_level": value,
                    "track": matched_track,
                    "match_score": None,  # optional extension if you want debugging
                }
            )

            self._mark_seen(key)

        return result
