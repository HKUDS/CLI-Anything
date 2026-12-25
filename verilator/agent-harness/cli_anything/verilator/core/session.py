"""Stateful session and undo/redo management for cli-anything-verilator."""

from __future__ import annotations

import copy
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MAX_UNDO_HISTORY = 50


def default_project_state(name: str = "soc_tb", top_module: str = "top") -> dict[str, Any]:
    """Return a clean initial project state dictionary."""
    now = datetime.now(timezone.utc).isoformat()
    return {
        "version": "1.0",
        "name": name,
        "top_module": top_module,
        "work_dir": "obj_dir",
        "sources": [],
        "waivers": [],
        "include_dirs": [],
        "defines": {},
        "parameters": {},
        "verilator_flags": ["--timing", "--assert", "-Wall", "-Wno-fatal"],
        "trace": {
            "enabled": True,
            "format": "vcd",
            "file": "sim.vcd",
            "depth": 99,
        },
        "coverage": {
            "enabled": False,
            "mode": "all",
            "dat_file": "coverage.dat",
        },
        "gtkw": {
            "dumpfile": "sim.vcd",
            "timestart": 0,
            "zoom": -1.0,
            "markers": {},
            "groups": [],
        },
        "last_build": None,
        "last_sim": None,
        "metadata": {
            "created": now,
            "modified": now,
            "software": "cli-anything-verilator 1.0.0",
        },
    }


class Session:
    """Manages project state, file persistence, and up to 50 undo/redo snapshots."""

    def __init__(self) -> None:
        self.state: dict[str, Any] | None = None
        self.project_path: str | None = None
        self.modified: bool = False
        self._undo_stack: list[tuple[str, dict[str, Any]]] = []
        self._redo_stack: list[tuple[str, dict[str, Any]]] = []
        self._history_log: list[dict[str, Any]] = []

    @property
    def is_open(self) -> bool:
        return self.state is not None

    def require_open(self) -> dict[str, Any]:
        if self.state is None:
            raise RuntimeError("No project is currently open. Use 'project new' or 'project open' first.")
        return self.state

    def snapshot(self, action: str) -> None:
        """Record current state on the undo stack before mutating."""
        if self.state is None:
            return
        self._undo_stack.append((action, copy.deepcopy(self.state)))
        if len(self._undo_stack) > MAX_UNDO_HISTORY:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self.modified = True
        self.state.setdefault("metadata", {})["modified"] = datetime.now(timezone.utc).isoformat()
        self._history_log.append({
            "index": len(self._history_log),
            "action": action,
            "timestamp": self.state["metadata"]["modified"],
        })

    def new_project(
        self,
        name: str = "soc_tb",
        top_module: str = "top",
        work_dir: str = "obj_dir",
        trace_format: str = "vcd",
    ) -> dict[str, Any]:
        self.state = default_project_state(name=name, top_module=top_module)
        self.state["work_dir"] = work_dir
        self.state["trace"]["format"] = trace_format
        self.state["trace"]["file"] = f"sim.{trace_format}"
        self.state["gtkw"]["dumpfile"] = f"sim.{trace_format}"
        self.project_path = None
        self.modified = True
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._history_log = [{
            "index": 0,
            "action": f"new_project({name})",
            "timestamp": self.state["metadata"]["created"],
        }]
        return self.state

    def open_project(self, path: str) -> dict[str, Any]:
        p = Path(path).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"Project file not found: {p}")
        with open(p, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict) or "top_module" not in data:
            raise ValueError(f"Invalid Verilator project JSON: {p}")
        # Fill missing keys from defaults so partial project files cannot produce
        # opaque KeyErrors in later commands; explicit values always win.
        defaults = default_project_state(name=data.get("name", "soc_tb"), top_module=data["top_module"])
        merged: dict[str, Any] = {**defaults, **data}
        for section in ("trace", "coverage", "gtkw", "metadata"):
            if isinstance(data.get(section), dict):
                merged[section] = {**defaults[section], **data[section]}
        self.state = merged
        self.project_path = str(p)
        self.modified = False
        self._undo_stack.clear()
        self._redo_stack.clear()
        # Another project may have overwritten the shared run directory's artifacts
        # since this project was saved; reject mismatched measurements on load.
        self._invalidate_stale_sim_artifacts()
        return self.state

    def save_project(self, path: str | None = None) -> str:
        state = self.require_open()
        target = path or self.project_path
        if not target:
            raise ValueError("No output path specified for saving project.")
        p = Path(target).expanduser().resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        state.setdefault("metadata", {})["modified"] = datetime.now(timezone.utc).isoformat()
        # Write to a temporary file and replace atomically: a failure midway (disk full,
        # interrupt) must not truncate an existing project file and lose its state.
        tmp = p.with_name(p.name + ".tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(state, fh, indent=2)
            os.replace(tmp, p)
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
        self.project_path = str(p)
        self.modified = False
        return str(p)

    @staticmethod
    def _sync_waiver_contents(prev_map: dict[str, str | None], next_map: dict[str, str | None]) -> None:
        all_paths = set(prev_map.keys()) | set(next_map.keys())
        for fpath in all_paths:
            if fpath not in next_map:
                continue
            if fpath in prev_map and prev_map[fpath] == next_map[fpath]:
                continue
            target_content = next_map[fpath]
            p = Path(fpath)
            if target_content is None:
                if p.is_file():
                    p.unlink()
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(target_content, encoding="utf-8")

    def _invalidate_stale_sim_artifacts(self) -> None:
        """Drop restored last_sim artifact refs whose files were replaced by later runs."""
        state = self.state
        last_sim = state.get("last_sim") if isinstance(state, dict) else None
        if not isinstance(last_sim, dict):
            return
        for key, sig_key, mtime_key, flag_key in (
            ("trace_file", "trace_signature", "trace_mtime_ns", "trace_invalidated"),
            ("coverage_file", "coverage_signature", "coverage_mtime_ns", "coverage_invalidated"),
        ):
            fpath = last_sim.get(key)
            recorded_sig = last_sim.get(sig_key)
            recorded_mtime = last_sim.get(mtime_key)
            if not fpath or (recorded_sig is None and recorded_mtime is None):
                continue
            try:
                st = Path(fpath).stat()
                current_sig: list[int] | None = [st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino]
                current_mtime: int | None = st.st_mtime_ns
            except OSError:
                current_sig = None
                current_mtime = None
            # The full signature decides: a timestamp-preserving copy keeps mtime but
            # changes ctime, size or inode. Older project files record mtime only.
            if recorded_sig is not None:
                stale = current_sig is None or list(recorded_sig) != current_sig
            else:
                stale = current_mtime != recorded_mtime
            if stale:
                last_sim[key] = None
                last_sim[sig_key] = None
                last_sim[mtime_key] = None
                last_sim[flag_key] = True

    def undo(self) -> dict[str, Any]:
        state = self.require_open()
        if not self._undo_stack:
            return {"undone": False, "reason": "Nothing to undo", "undo_depth": 0}
        action, prev_state = self._undo_stack.pop()
        self._redo_stack.append((action, copy.deepcopy(state)))
        self._sync_waiver_contents(
            state.get("_waiver_contents", {}),
            prev_state.get("_waiver_contents", {}),
        )
        self.state = prev_state
        self._invalidate_stale_sim_artifacts()
        self.modified = True
        return {
            "undone": True,
            "action": action,
            "undo_depth": len(self._undo_stack),
            "redo_depth": len(self._redo_stack),
        }

    def redo(self) -> dict[str, Any]:
        state = self.require_open()
        if not self._redo_stack:
            return {"redone": False, "reason": "Nothing to redo", "redo_depth": 0}
        action, next_state = self._redo_stack.pop()
        self._undo_stack.append((action, copy.deepcopy(state)))
        self._sync_waiver_contents(
            state.get("_waiver_contents", {}),
            next_state.get("_waiver_contents", {}),
        )
        self.state = next_state
        self._invalidate_stale_sim_artifacts()
        self.modified = True
        return {
            "redone": True,
            "action": action,
            "undo_depth": len(self._undo_stack),
            "redo_depth": len(self._redo_stack),
        }

    def status(self) -> dict[str, Any]:
        return {
            "is_open": self.is_open,
            "project_path": self.project_path,
            "name": self.state.get("name") if self.state else None,
            "top_module": self.state.get("top_module") if self.state else None,
            "modified": self.modified,
            "undo_depth": len(self._undo_stack),
            "redo_depth": len(self._redo_stack),
            "sources_count": len(self.state.get("sources", [])) if self.state else 0,
        }

    def history(self) -> list[dict[str, Any]]:
        return list(self._history_log)
