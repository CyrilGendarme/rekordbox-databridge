from copy import deepcopy
from typing import Dict, List, Optional

from src.rekordbox_data_pooling.models import TrackInfo

class TrackStateMachine:
    """
    Stores track history and computes transitions.
    """

    _instance: Optional["TrackStateMachine"] = None

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        self._prev_ids: Dict[int, Optional[int]] = {}
        self._tracks: List[TrackInfo] = []
        self.last_watermark: str = ""

    @property
    def tracks(self) -> List[TrackInfo]:
        return deepcopy(self._tracks)

    def update(
        self,
        players: Dict[int, TrackInfo],
        watermark: str,
    ) -> List[tuple[str, TrackInfo]]:
        """
        Apply a new snapshot.

        Returns:
            [
                ("track_loaded", track),
                ("track_changed", track),
                ...
            ]
        """
        events: List[tuple[str, TrackInfo]] = []

        if watermark <= self.last_watermark:
            return events

        self.last_watermark = watermark

        for rank, track in players.items():
            is_new_track = (
                track.track_id is not None
                and track.track_id != self._prev_ids.get(rank)
            )

            if is_new_track:
                self._tracks.append(deepcopy(track))

                self._prev_ids[rank] = track.track_id

                events.append(("track_loaded", track))

            events.append(("track_changed", track))

        return events
