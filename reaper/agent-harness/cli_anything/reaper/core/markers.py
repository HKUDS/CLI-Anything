"""REAPER CLI - Markers and regions management module."""

from typing import Any, Dict, List, Optional


def _next_marker_id(project: Dict[str, Any]) -> int:
    used = {m.get("id") for m in project.get("markers", [])}
    used |= {r.get("id") for r in project.get("regions", [])}
    i = 1
    while i in used:
        i += 1
    return i


def list_markers(project: Dict[str, Any]) -> List[Dict[str, Any]]:
    markers = [{"kind": "marker", **m} for m in project.get("markers", [])]
    regions = [{"kind": "region", **r} for r in project.get("regions", [])]
    return sorted(markers + regions, key=lambda x: x.get("position", 0))


def add_marker(
    project: Dict[str, Any],
    name: str,
    position: float,
    color: Optional[str] = None,
) -> Dict[str, Any]:
    if position < 0:
        raise ValueError("Marker position must be >= 0.")
    new_id = _next_marker_id(project)
    marker = {"id": new_id, "name": name, "position": position, "color": color}
    project.setdefault("markers", []).append(marker)
    return marker


def add_region(
    project: Dict[str, Any],
    name: str,
    start: float,
    end: float,
    color: Optional[str] = None,
) -> Dict[str, Any]:
    if start < 0:
        raise ValueError("Region start must be >= 0.")
    if end <= start:
        raise ValueError("Region end must be after start.")
    new_id = _next_marker_id(project)
    region = {"id": new_id, "name": name, "position": start, "end": end, "color": color}
    project.setdefault("regions", []).append(region)
    return region


def remove_marker(project: Dict[str, Any], marker_id: int) -> Dict[str, Any]:
    for lst_key in ("markers", "regions"):
        lst = project.get(lst_key, [])
        for i, m in enumerate(lst):
            if m.get("id") == marker_id:
                return lst.pop(i)
    raise KeyError(f"Marker/region {marker_id} not found.")


def rename_marker(project: Dict[str, Any], marker_id: int, name: str) -> None:
    for lst_key in ("markers", "regions"):
        for m in project.get(lst_key, []):
            if m.get("id") == marker_id:
                m["name"] = name
                return
    raise KeyError(f"Marker/region {marker_id} not found.")


def move_marker(project: Dict[str, Any], marker_id: int, position: float) -> None:
    if position < 0:
        raise ValueError("Position must be >= 0.")
    for lst_key in ("markers", "regions"):
        for m in project.get(lst_key, []):
            if m.get("id") == marker_id:
                m["position"] = position
                return
    raise KeyError(f"Marker/region {marker_id} not found.")
