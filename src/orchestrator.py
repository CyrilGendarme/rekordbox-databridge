from collections import deque
from datetime import datetime
from typing import Callable, Any, Optional
from rapidfuzz import fuzz
import re

from src.rekordbox_data_pooling.state import TrackStateMachine
from src.rekordbox_capture_ocr.state import RerkordboxAppState
from src.virtual_midi_listener.state import MixerStateMirror

EventSubscriber = Callable[[dict[str, Any]], None]


class Orchestrator:
    _instance: Optional["Orchestrator"] = None

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self, dedup_size: int = 4):
        if getattr(self, "_initialized", False):
            return

        self.tracks_state_machine = TrackStateMachine()
        self.rekordbox_app_state = RerkordboxAppState()
        self.mixer_state_mirror = MixerStateMirror()

        self._last_20_tracks: deque[Any] = deque(maxlen=20)
        # keeps last emitted (channel:track) keys
        self._last_emitted = deque(maxlen=dedup_size)
        self._subscribers: list[EventSubscriber] = []

        self._initialized = True

    def _normalize(self, text: str) -> str:
        if not text:
            return ""

        text = text.lower()

        # OCR often confuses these
        text = text.replace("|", "i")
        text = text.replace("’", "'")

        # keep letters/numbers/spaces only
        text = re.sub(r"[^a-z0-9\s]", " ", text)

        # collapse spaces
        text = re.sub(r"\s+", " ", text).strip()

        return text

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

    def get_last_20_tracks(self):
        return list(self._last_20_tracks)

    def _track_key(self, channel: str, track_title: str | None) -> str:
        return f"{channel}:{self._normalize(track_title or '')}"

    def _is_seen(self, key: str) -> bool:
        return key in self._last_emitted

    def _mark_seen(self, key: str) -> None:
        self._last_emitted.append(key)

    def subscribe(self, fn: EventSubscriber) -> None:
        self._subscribers.append(fn)

    def unsubscribe(self, fn: EventSubscriber) -> None:
        try:  # In case subscriber is not in the list yet
            self._subscribers.remove(fn)
        except ValueError:
            pass

    def _emit(self, event: dict[str, Any]) -> None:
        print(f"*****Emitting event: {event}")

        for fn in list(self._subscribers):  # copy = safe during iteration
            print(f"*** Emitting to subscriber: {fn}")
            try:
                fn(event)
            except Exception:
                # avoid breaking pipeline due to subscriber crash
                pass

    def push_track(self, track: Any, channel: str = "manual") -> dict[str, Any]:
        """Manually inject a track as if it had been caught on a deck."""
        event = {
            "channel": channel,
            "ocr_title": track.title or "",
            "mixer_level": 1.0,
            "track": track,
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        self._last_20_tracks.append(event)
        self._emit(event)
        return event

    # -------------------------
    # main pipeline
    # -------------------------

    def update(self) -> list[dict[str, Any]]:
        mixer_values = self.mixer_state_mirror.normalized
        captures = self.rekordbox_app_state.stored_captures
        recent_tracks = self.tracks_state_machine.tracks

        for channel_name, captures in captures.items():
            if not captures["text"]:
                continue

            channel_id = channel_name.replace("channel_", "")

            value = mixer_values.get(channel_name, 0.0)

            # only active channels
            if value < 0.5:
                continue

            # fuzzy match (better than exact compare)
            matched_track = self._best_track_match(captures["text"], recent_tracks)

            if matched_track is None:
                continue

            key = self._track_key(channel_id, captures["text"])

            # dedupe
            if self._is_seen(key):
                continue

            event = {
                "channel": channel_id,
                "ocr_title": captures["text"],
                "mixer_level": value,
                "track": matched_track,
                "channel": channel_name,
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }

            self._last_20_tracks.append(event)
            self._mark_seen(key)
            self._emit(event)
