"""REAPER CLI - Track management module."""

from typing import Any, Dict, List, Optional


TRACK_TYPES = ("audio", "midi", "bus", "folder")
VALID_COLORS = {
    "red": "#FF0000", "green": "#00FF00", "blue": "#0000FF",
    "yellow": "#FFFF00", "purple": "#800080", "orange": "#FFA500",
    "cyan": "#00FFFF", "white": "#FFFFFF", "gray": "#808080", "black": "#000000",
}


def _next_id(tracks: List[Dict]) -> int:
    used = {t.get("id") for t in tracks}
    i = 0
    while i in used:
        i += 1
    return i


def _get_track(project: Dict[str, Any], track_id: int) -> Dict[str, Any]:
    for t in project.get("tracks", []):
        if t.get("id") == track_id:
            return t
    raise KeyError(f"Track {track_id} not found.")


def list_tracks(project: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        {
            "id": t["id"],
            "name": t["name"],
            "type": t.get("type", "audio"),
            "volume": t.get("volume", 1.0),
            "pan": t.get("pan", 0.0),
            "muted": t.get("muted", False),
            "soloed": t.get("soloed", False),
            "armed": t.get("armed", False),
            "color": t.get("color"),
            "items": len(t.get("items", [])),
            "fx": len(t.get("fx", [])),
        }
        for t in project.get("tracks", [])
    ]


def add_track(
    project: Dict[str, Any],
    name: Optional[str] = None,
    track_type: str = "audio",
    volume: float = 1.0,
    pan: float = 0.0,
    color: Optional[str] = None,
) -> Dict[str, Any]:
    if track_type not in TRACK_TYPES:
        raise ValueError(f"Track type must be one of: {', '.join(TRACK_TYPES)}")
    if not (0.0 <= volume <= 4.0):
        raise ValueError("Volume must be between 0.0 and 4.0 (0 dB = 1.0).")
    if not (-1.0 <= pan <= 1.0):
        raise ValueError("Pan must be between -1.0 (L) and 1.0 (R).")

    tracks = project.setdefault("tracks", [])
    new_id = _next_id(tracks)
    if name is None:
        name = f"Track {new_id + 1}"

    if color and color.lower() in VALID_COLORS:
        color = VALID_COLORS[color.lower()]

    track = {
        "id": new_id,
        "name": name,
        "type": track_type,
        "volume": volume,
        "pan": pan,
        "muted": False,
        "soloed": False,
        "armed": False,
        "color": color,
        "fx": [],
        "items": [],
    }
    tracks.append(track)
    return track


def remove_track(project: Dict[str, Any], track_id: int) -> Dict[str, Any]:
    tracks = project.get("tracks", [])
    for i, t in enumerate(tracks):
        if t.get("id") == track_id:
            return tracks.pop(i)
    raise KeyError(f"Track {track_id} not found.")


def rename_track(project: Dict[str, Any], track_id: int, name: str) -> None:
    _get_track(project, track_id)["name"] = name


def set_mute(project: Dict[str, Any], track_id: int, muted: bool) -> None:
    _get_track(project, track_id)["muted"] = muted


def set_solo(project: Dict[str, Any], track_id: int, soloed: bool) -> None:
    _get_track(project, track_id)["soloed"] = soloed


def set_arm(project: Dict[str, Any], track_id: int, armed: bool) -> None:
    _get_track(project, track_id)["armed"] = armed


def set_volume(project: Dict[str, Any], track_id: int, volume: float) -> None:
    if not (0.0 <= volume <= 4.0):
        raise ValueError("Volume must be between 0.0 and 4.0.")
    _get_track(project, track_id)["volume"] = volume


def set_pan(project: Dict[str, Any], track_id: int, pan: float) -> None:
    if not (-1.0 <= pan <= 1.0):
        raise ValueError("Pan must be between -1.0 and 1.0.")
    _get_track(project, track_id)["pan"] = pan


def set_color(project: Dict[str, Any], track_id: int, color: str) -> None:
    if color.lower() in VALID_COLORS:
        color = VALID_COLORS[color.lower()]
    _get_track(project, track_id)["color"] = color


def get_track(project: Dict[str, Any], track_id: int) -> Dict[str, Any]:
    return _get_track(project, track_id)
