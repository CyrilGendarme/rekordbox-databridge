"""
Simple example: print every track change to stdout.
"""
import time
from src import RekordboxBridge
from src.models import TrackInfo

def handle_change(track: TrackInfo):
    print(f"[Player {track.player_number}] {track.state.value.upper()}: "
          f"{track.title} — {track.artist}  |  BPM {track.bpm}")

bridge = RekordboxBridge()
bridge.on_track_change = handle_change

bridge.start()
print("Listening… press Ctrl+C to stop.")
try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    bridge.stop()