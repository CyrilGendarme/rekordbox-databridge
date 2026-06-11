"""
Session event handlers and example use-case actions.

These are concrete implementations of session callbacks (on_session_end, etc.)
suitable for use as-is or as starting points for custom integrations.
"""

import json
from pathlib import Path
import xml.etree.ElementTree as ET

from .rekordbox_data_pooling.models import Session, TrackInfo

def _track_to_dict(track: TrackInfo) -> dict:
    return {
        "track_id": track.track_id,
        "title": track.title,
        "artist": track.artist,
        "album": track.album,
        "genre": track.genre,
        "label": track.label,
        "comment": track.comment,
        "file_path": track.file_path,
        "duration_ms": track.duration_ms,
        "last_played_at": track.last_played_at,
        "history_rank": track.history_rank,
        "source_deck": track.source_deck,
        "bpm": track.bpm,
        "key": track.key,
        "rating": track.rating,
        "state": track.state.value,
        "position_ms": track.position_ms,
        "pitch": track.pitch,
        "is_master": track.is_master,
        "is_on_air": track.is_on_air,
        "cue_points": track.cue_points,
    }


def _session_payload(session: Session, played_tracks: list[TrackInfo]) -> dict:
    return {
        "session": {
            "started_at": session.since_sql(),
            "ended_at": (
                session.ended_at.strftime("%Y-%m-%d %H:%M:%S")
                if session.ended_at
                else None
            ),
            "track_count": len(played_tracks),
        },
        "tracks": [_track_to_dict(track) for track in played_tracks],
    }


def save_session_to_json(
    session: Session,
    played_tracks: list[TrackInfo],
    output_dir: str = "output/session_logs",
) -> Path:
    """Save session metadata and played tracks to a JSON file."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    started = session.started_at.strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"session_{started}.json"
    payload = _session_payload(session, played_tracks)

    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    return path


def save_session_to_xml(
    session: Session,
    played_tracks: list[TrackInfo],
    output_dir: str = "output/session_logs",
) -> Path:
    """Save session metadata and played tracks to an XML file."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    started = session.started_at.strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"session_{started}.xml"

    ended = session.ended_at.strftime("%Y-%m-%d %H:%M:%S") if session.ended_at else ""
    root = ET.Element("session")
    root.set("started_at", session.since_sql())
    root.set("ended_at", ended)
    root.set("track_count", str(len(played_tracks)))

    tracks_el = ET.SubElement(root, "tracks")
    for track in played_tracks:
        track_el = ET.SubElement(tracks_el, "track")
        for key, value in _track_to_dict(track).items():
            field_el = ET.SubElement(track_el, key)
            if isinstance(value, list):
                field_el.text = json.dumps(value, ensure_ascii=True)
            elif value is None:
                field_el.text = ""
            else:
                field_el.text = str(value)

    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return path


def save_session_to_txt(
    session: Session,
    played_tracks: list[TrackInfo],
    output_dir: str = "output/session_logs",
) -> None:
    """Legacy helper: save a plain text snapshot of the session."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    started = session.started_at.strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"session_{started}.txt"
    ended = session.ended_at.strftime("%Y-%m-%d %H:%M:%S") if session.ended_at else ""

    lines = [
        "Rekordbox DataBridge Session",
        f"started_at: {session.since_sql()}",
        f"ended_at:   {ended}",
        f"tracks:     {len(played_tracks)}",
        "",
    ]

    for idx, t in enumerate(played_tracks, start=1):
        lines.append(
            f"{idx:03d}. id={t.track_id or '?'} title={t.title or '?'} artist={t.artist or '?'} "
            f"deck={t.source_deck if t.source_deck is not None else '?'} "
            f"played_at={t.last_played_at or '?'}"
        )

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def save_session_to_files(
    session: Session,
    played_tracks: list[TrackInfo],
    output_dir: str = "output/session_logs",
) -> None:
    """Primary use case: store live session tracks as both JSON and XML."""
    save_session_to_json(session, played_tracks, output_dir)
    save_session_to_xml(session, played_tracks, output_dir)
