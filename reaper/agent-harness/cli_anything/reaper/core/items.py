"""REAPER CLI - Media item management module."""

import os
from typing import Any, Dict, List, Optional


def _get_track(project: Dict[str, Any], track_id: int) -> Dict[str, Any]:
    for t in project.get("tracks", []):
        if t.get("id") == track_id:
            return t
    raise KeyError(f"Track {track_id} not found.")


def _next_item_id(tracks: List[Dict]) -> int:
    used = set()
    for t in tracks:
        for item in t.get("items", []):
            used.add(item.get("id"))
    i = 0
    while i in used:
        i += 1
    return i


def list_items(project: Dict[str, Any], track_id: Optional[int] = None) -> List[Dict[str, Any]]:
    results = []
    for t in project.get("tracks", []):
        if track_id is not None and t.get("id") != track_id:
            continue
        for item in t.get("items", []):
            results.append({**item, "track_id": t["id"], "track_name": t["name"]})
    return results


def add_item(
    project: Dict[str, Any],
    track_id: int,
    source: str,
    position: float = 0.0,
    length: Optional[float] = None,
    name: Optional[str] = None,
    volume: float = 1.0,
    offset: float = 0.0,
) -> Dict[str, Any]:
    track = _get_track(project, track_id)
    if position < 0:
        raise ValueError("Position must be >= 0.")
    if length is not None and length <= 0:
        raise ValueError("Length must be positive.")
    if not (0.0 <= volume <= 4.0):
        raise ValueError("Volume must be between 0.0 and 4.0.")

    new_id = _next_item_id(project.get("tracks", []))
    if name is None:
        name = os.path.basename(source)

    item = {
        "id": new_id,
        "name": name,
        "source": source,
        "position": position,
        "length": length,
        "offset": offset,
        "volume": volume,
        "muted": False,
        "loop": False,
        "fade_in": 0.0,
        "fade_out": 0.0,
    }
    track.setdefault("items", []).append(item)
    return item


def remove_item(project: Dict[str, Any], item_id: int) -> Dict[str, Any]:
    for t in project.get("tracks", []):
        items = t.get("items", [])
        for i, item in enumerate(items):
            if item.get("id") == item_id:
                return items.pop(i)
    raise KeyError(f"Item {item_id} not found.")


def _get_item(project: Dict[str, Any], item_id: int) -> Dict[str, Any]:
    for t in project.get("tracks", []):
        for item in t.get("items", []):
            if item.get("id") == item_id:
                return item
    raise KeyError(f"Item {item_id} not found.")


def move_item(project: Dict[str, Any], item_id: int, position: float) -> None:
    if position < 0:
        raise ValueError("Position must be >= 0.")
    _get_item(project, item_id)["position"] = position


def set_item_length(project: Dict[str, Any], item_id: int, length: float) -> None:
    if length <= 0:
        raise ValueError("Length must be positive.")
    _get_item(project, item_id)["length"] = length


def set_item_volume(project: Dict[str, Any], item_id: int, volume: float) -> None:
    if not (0.0 <= volume <= 4.0):
        raise ValueError("Volume must be between 0.0 and 4.0.")
    _get_item(project, item_id)["volume"] = volume


def set_item_mute(project: Dict[str, Any], item_id: int, muted: bool) -> None:
    _get_item(project, item_id)["muted"] = muted


def set_item_loop(project: Dict[str, Any], item_id: int, loop: bool) -> None:
    _get_item(project, item_id)["loop"] = loop


def set_item_fades(
    project: Dict[str, Any],
    item_id: int,
    fade_in: Optional[float] = None,
    fade_out: Optional[float] = None,
) -> None:
    item = _get_item(project, item_id)
    if fade_in is not None:
        if fade_in < 0:
            raise ValueError("Fade in must be >= 0.")
        item["fade_in"] = fade_in
    if fade_out is not None:
        if fade_out < 0:
            raise ValueError("Fade out must be >= 0.")
        item["fade_out"] = fade_out


def split_item(project: Dict[str, Any], item_id: int, position: float) -> Dict[str, Any]:
    """Split item at position (seconds). Returns the new right-side item."""
    item = _get_item(project, item_id)
    item_pos = item.get("position", 0.0)
    item_len = item.get("length")

    if position <= item_pos:
        raise ValueError("Split position must be after item start.")
    if item_len is not None and position >= item_pos + item_len:
        raise ValueError("Split position must be before item end.")

    left_len = position - item_pos
    right_offset = item.get("offset", 0.0) + left_len

    # Find which track this item belongs to
    for t in project.get("tracks", []):
        for it in t.get("items", []):
            if it.get("id") == item_id:
                new_id = _next_item_id(project.get("tracks", []))
                new_item = {
                    **item,
                    "id": new_id,
                    "position": position,
                    "offset": right_offset,
                    "length": (item_len - left_len) if item_len is not None else None,
                }
                item["length"] = left_len
                t["items"].append(new_item)
                return new_item

    raise KeyError(f"Item {item_id} not found in any track.")
