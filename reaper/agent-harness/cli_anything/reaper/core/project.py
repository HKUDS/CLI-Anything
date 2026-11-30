"""REAPER CLI - Project management module."""

import json
import os
from datetime import datetime
from typing import Any, Dict, Optional


def _new_project(
    name: str = "Untitled",
    bpm: float = 120.0,
    time_sig_num: int = 4,
    time_sig_denom: int = 4,
    sample_rate: int = 44100,
) -> Dict[str, Any]:
    if bpm <= 0:
        raise ValueError("BPM must be positive.")
    if time_sig_num < 1 or time_sig_denom not in (1, 2, 4, 8, 16, 32):
        raise ValueError("Invalid time signature.")
    if sample_rate not in (22050, 44100, 48000, 88200, 96000, 176400, 192000):
        raise ValueError(f"Unsupported sample rate: {sample_rate}")

    now = datetime.now().isoformat()
    return {
        "name": name,
        "bpm": bpm,
        "time_sig_num": time_sig_num,
        "time_sig_denom": time_sig_denom,
        "sample_rate": sample_rate,
        "tracks": [],
        "markers": [],
        "regions": [],
        "render": {
            "output_path": "",
            "format": "wav",
            "sample_rate": sample_rate,
            "bit_depth": 24,
            "channels": 2,
            "normalize": False,
            "dither": False,
        },
        "metadata": {
            "created": now,
            "modified": now,
            "version": "1.0.0",
        },
    }


def new_project(
    name: str = "Untitled",
    bpm: float = 120.0,
    time_sig_num: int = 4,
    time_sig_denom: int = 4,
    sample_rate: int = 44100,
) -> Dict[str, Any]:
    return _new_project(name, bpm, time_sig_num, time_sig_denom, sample_rate)


def open_project(path: str) -> Dict[str, Any]:
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Project file not found: {path}")
    with open(path, "r", encoding="utf-8") as f:
        project = json.load(f)
    # Validate minimal structure
    if "tracks" not in project:
        raise ValueError("Invalid project file: missing 'tracks' key.")
    return project


def get_info(project: Dict[str, Any]) -> Dict[str, Any]:
    tracks = project.get("tracks", [])
    total_items = sum(len(t.get("items", [])) for t in tracks)
    total_fx = sum(len(t.get("fx", [])) for t in tracks)
    markers = project.get("markers", [])
    regions = project.get("regions", [])
    return {
        "name": project.get("name", "Untitled"),
        "bpm": project.get("bpm", 120.0),
        "time_signature": f"{project.get('time_sig_num', 4)}/{project.get('time_sig_denom', 4)}",
        "sample_rate": project.get("sample_rate", 44100),
        "tracks": len(tracks),
        "items": total_items,
        "fx_total": total_fx,
        "markers": len(markers),
        "regions": len(regions),
        "created": project.get("metadata", {}).get("created", ""),
        "modified": project.get("metadata", {}).get("modified", ""),
    }


def set_bpm(project: Dict[str, Any], bpm: float) -> None:
    if bpm <= 0:
        raise ValueError("BPM must be positive.")
    project["bpm"] = bpm


def set_time_signature(project: Dict[str, Any], num: int, denom: int) -> None:
    if num < 1:
        raise ValueError("Numerator must be >= 1.")
    if denom not in (1, 2, 4, 8, 16, 32):
        raise ValueError("Denominator must be 1, 2, 4, 8, 16, or 32.")
    project["time_sig_num"] = num
    project["time_sig_denom"] = denom
