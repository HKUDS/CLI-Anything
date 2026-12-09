"""Project inspection & Structured Text (.st) file helpers for OpenPLC Editor v4."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

POU_DIRS: dict[str, str] = {
    "program": "pous/programs",
    "function": "pous/functions",
    "function-block": "pous/function-blocks",
}


def resolve_pou_path(project_dir: str | Path, kind: str, name: str, ext: str) -> Path:
    """Resolve and validate a POU file path inside `<project>/pous/...`."""
    if kind not in POU_DIRS:
        raise ValueError(f'Invalid POU kind "{kind}". Expected one of: {", ".join(POU_DIRS)}.')
    if not re.match(r"^[A-Za-z_]\w*$", name):
        raise ValueError(f'Invalid POU name "{name}". Must be a valid IEC identifier.')
    target_dir = Path(project_dir) / POU_DIRS[kind]
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir / f"{name}.{ext}"


def list_project_pous(project_dir: str | Path) -> list[dict[str, str]]:
    """List all POUs (`program`, `function`, `function-block`) in a project."""
    root = Path(project_dir)
    results: list[dict[str, str]] = []
    for kind, rel_dir in POU_DIRS.items():
        pou_dir = root / rel_dir
        if not pou_dir.is_dir():
            continue
        for entry in sorted(pou_dir.iterdir()):
            if not entry.is_file():
                continue
            results.append(
                {
                    "kind": kind,
                    "name": entry.stem,
                    "language": entry.suffix.lstrip("."),
                    "path": str(entry),
                }
            )
    return results


def read_project_summary(project_dir: str | Path) -> dict[str, Any]:
    """Read `project.json`, `devices/configuration.json`, server configs, and POU list."""
    root = Path(project_dir)
    project_json = root / "project.json"
    if not project_json.is_file():
        raise RuntimeError(f"No project.json found at {root}")

    project = json.loads(project_json.read_text(encoding="utf-8"))
    dev_cfg_path = root / "devices" / "configuration.json"
    dev_cfg = json.loads(dev_cfg_path.read_text(encoding="utf-8")) if dev_cfg_path.is_file() else None

    servers: list[Any] = []
    servers_dir = root / "devices" / "servers"
    if servers_dir.is_dir():
        for f in sorted(servers_dir.glob("*.json")):
            servers.append(json.loads(f.read_text(encoding="utf-8")))

    resource = project.get("data", {}).get("configuration", {}).get("resource", {})
    return {
        "status": "ok",
        "projectDir": str(root),
        "meta": project.get("meta"),
        "tasks": resource.get("tasks", []),
        "instances": resource.get("instances", []),
        "globalVariables": resource.get("globalVariables", []),
        "deviceConfiguration": dev_cfg,
        "servers": servers,
        "pous": list_project_pous(root),
    }


def read_pou_file(project_dir: str | Path, kind: str, name: str, language: str = "st") -> str:
    """Read any text-based POU file (`.st`, `.il`, `.py`, `.cpp`, `.ld`, `.fbd`, `.sfc`)."""
    ext = language.lstrip(".").lower()
    path = resolve_pou_path(project_dir, kind, name, ext)
    if not path.is_file():
        raise RuntimeError(f"POU not found: {path}")
    return path.read_text(encoding="utf-8")


def write_pou_file(project_dir: str | Path, kind: str, name: str, content: str, language: str = "st") -> Path:
    """Write any text-based POU file (`.st`, `.il`, `.py`, `.cpp`, `.ld`, `.fbd`, `.sfc`)."""
    ext = language.lstrip(".").lower()
    path = resolve_pou_path(project_dir, kind, name, ext)
    path.write_text(content.rstrip() + "\n", encoding="utf-8")
    return path


def read_st_pou(project_dir: str | Path, kind: str, name: str) -> str:
    """Read Structured Text (.st) POU file contents."""
    return read_pou_file(project_dir, kind, name, "st")


def write_st_pou(project_dir: str | Path, kind: str, name: str, content: str) -> Path:
    """Write Structured Text (.st) POU file contents."""
    return write_pou_file(project_dir, kind, name, content, "st")
