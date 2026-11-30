"""REAPER CLI - Session management with undo/redo."""

import json
import os
import copy
from typing import Any, Dict, List, Optional
from datetime import datetime


def _atomic_write_json(path: str, data: Any, **kwargs) -> None:
    """Write JSON atomically to path."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, **kwargs)
    os.replace(tmp, path)


class Session:
    """Manages REAPER project state with undo/redo history."""

    MAX_UNDO = 50

    def __init__(self):
        self.project: Optional[Dict[str, Any]] = None
        self.project_path: Optional[str] = None
        self._undo_stack: List[Dict[str, Any]] = []
        self._redo_stack: List[Dict[str, Any]] = []
        self._modified: bool = False
        self.reaper_url: Optional[str] = None
        self.reaper_password: Optional[str] = None

    def has_project(self) -> bool:
        return self.project is not None

    def get_project(self) -> Dict[str, Any]:
        if self.project is None:
            raise RuntimeError("No project loaded. Use 'project new' or 'project open' first.")
        return self.project

    def set_project(self, project: Dict[str, Any], path: Optional[str] = None) -> None:
        self.project = project
        self.project_path = path
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._modified = False

    def snapshot(self, description: str = "") -> None:
        """Save current state to undo stack before a mutation."""
        if self.project is None:
            return
        self._undo_stack.append({
            "project": copy.deepcopy(self.project),
            "description": description,
            "timestamp": datetime.now().isoformat(),
        })
        if len(self._undo_stack) > self.MAX_UNDO:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._modified = True

    def undo(self) -> str:
        if not self._undo_stack:
            raise RuntimeError("Nothing to undo.")
        if self.project is None:
            raise RuntimeError("No project loaded.")
        self._redo_stack.append({
            "project": copy.deepcopy(self.project),
            "description": "redo point",
            "timestamp": datetime.now().isoformat(),
        })
        state = self._undo_stack.pop()
        self.project = state["project"]
        self._modified = True
        return state.get("description", "")

    def redo(self) -> str:
        if not self._redo_stack:
            raise RuntimeError("Nothing to redo.")
        if self.project is None:
            raise RuntimeError("No project loaded.")
        self._undo_stack.append({
            "project": copy.deepcopy(self.project),
            "description": "undo point",
            "timestamp": datetime.now().isoformat(),
        })
        state = self._redo_stack.pop()
        self.project = state["project"]
        self._modified = True
        return state.get("description", "")

    def save(self, path: Optional[str] = None) -> str:
        if self.project is None:
            raise RuntimeError("No project to save.")
        save_path = path or self.project_path
        if not save_path:
            raise ValueError("No save path specified. Use 'project save PATH'.")
        self.project["metadata"]["modified"] = datetime.now().isoformat()
        _atomic_write_json(save_path, self.project, indent=2, sort_keys=True, default=str)
        self.project_path = save_path
        self._modified = False
        return save_path

    def status(self) -> Dict[str, Any]:
        return {
            "has_project": self.project is not None,
            "project_path": self.project_path,
            "modified": self._modified,
            "undo_steps": len(self._undo_stack),
            "redo_steps": len(self._redo_stack),
            "project_name": self.project.get("name", "untitled") if self.project else None,
            "reaper_url": self.reaper_url,
        }

    def history(self) -> List[Dict[str, str]]:
        return [
            {"index": i, "description": s.get("description", ""), "timestamp": s.get("timestamp", "")}
            for i, s in enumerate(reversed(self._undo_stack))
        ]
