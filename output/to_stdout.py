"""
Simple example: print every track change to stdout.
"""

import time
from src import RekordboxBridge
from src.rekordbox_data_pooling.models import TrackInfo

def handle_change(track: TrackInfo):
    print(
        f"{track.state.value.upper()}: "
        f"{track.title} — {track.artist}  |  "
        f"Last Played At {track.last_played_at or '?'}"
    )


bridge = RekordboxBridge()
bridge.on_track_change = handle_change

bridge.start()
print("Listening… press Ctrl+C to stop.")
try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    bridge.stop()
