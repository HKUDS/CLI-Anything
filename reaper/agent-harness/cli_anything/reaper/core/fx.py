"""REAPER CLI - FX chain management module."""

from typing import Any, Dict, List, Optional


KNOWN_NATIVE_FX = [
    "ReaComp", "ReaEQ", "ReaGate", "ReaDelay", "ReaVerbate", "ReaStream",
    "ReaFir", "ReaPitch", "ReaSamplomatic5000", "ReaBandComp",
]


def _get_track(project: Dict[str, Any], track_id: int) -> Dict[str, Any]:
    for t in project.get("tracks", []):
        if t.get("id") == track_id:
            return t
    raise KeyError(f"Track {track_id} not found.")


def _next_fx_id(track: Dict[str, Any]) -> int:
    used = {fx.get("id") for fx in track.get("fx", [])}
    i = 0
    while i in used:
        i += 1
    return i


def _get_fx(track: Dict[str, Any], fx_id: int) -> Dict[str, Any]:
    for fx in track.get("fx", []):
        if fx.get("id") == fx_id:
            return fx
    raise KeyError(f"FX {fx_id} not found on track {track.get('id')}.")


def list_fx(project: Dict[str, Any], track_id: int) -> List[Dict[str, Any]]:
    track = _get_track(project, track_id)
    return [
        {
            "id": fx["id"],
            "name": fx["name"],
            "type": fx.get("type", "vst"),
            "enabled": fx.get("enabled", True),
            "preset": fx.get("preset"),
            "params": fx.get("params", {}),
        }
        for fx in track.get("fx", [])
    ]


def add_fx(
    project: Dict[str, Any],
    track_id: int,
    name: str,
    fx_type: str = "vst",
    preset: Optional[str] = None,
) -> Dict[str, Any]:
    valid_types = ("vst", "vst3", "js", "native", "au", "clap")
    if fx_type not in valid_types:
        raise ValueError(f"FX type must be one of: {', '.join(valid_types)}")

    track = _get_track(project, track_id)
    new_id = _next_fx_id(track)

    fx = {
        "id": new_id,
        "name": name,
        "type": fx_type,
        "enabled": True,
        "preset": preset,
        "params": {},
    }
    track.setdefault("fx", []).append(fx)
    return fx


def remove_fx(project: Dict[str, Any], track_id: int, fx_id: int) -> Dict[str, Any]:
    track = _get_track(project, track_id)
    fx_list = track.get("fx", [])
    for i, fx in enumerate(fx_list):
        if fx.get("id") == fx_id:
            return fx_list.pop(i)
    raise KeyError(f"FX {fx_id} not found on track {track_id}.")


def set_fx_enabled(project: Dict[str, Any], track_id: int, fx_id: int, enabled: bool) -> None:
    track = _get_track(project, track_id)
    _get_fx(track, fx_id)["enabled"] = enabled


def set_fx_param(
    project: Dict[str, Any],
    track_id: int,
    fx_id: int,
    param: str,
    value: Any,
) -> None:
    track = _get_track(project, track_id)
    fx = _get_fx(track, fx_id)
    fx.setdefault("params", {})[param] = value


def set_fx_preset(project: Dict[str, Any], track_id: int, fx_id: int, preset: str) -> None:
    track = _get_track(project, track_id)
    _get_fx(track, fx_id)["preset"] = preset


def move_fx(project: Dict[str, Any], track_id: int, fx_id: int, new_index: int) -> None:
    """Move FX to a different position in the chain."""
    track = _get_track(project, track_id)
    fx_list = track.get("fx", [])
    for i, fx in enumerate(fx_list):
        if fx.get("id") == fx_id:
            if new_index < 0 or new_index >= len(fx_list):
                raise IndexError(f"FX index {new_index} out of range.")
            fx_list.insert(new_index, fx_list.pop(i))
            return
    raise KeyError(f"FX {fx_id} not found on track {track_id}.")
