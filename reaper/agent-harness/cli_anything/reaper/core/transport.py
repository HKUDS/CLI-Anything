"""REAPER CLI - Live transport control via REAPER HTTP API.

Requires REAPER's built-in HTTP control surface:
  REAPER > Preferences > Control/OSC/Web > Add > Web browser interface
  Default port: 8080

Action IDs reference: https://www.reaper.fm/sdk/reascript/reascripthelp.html
"""

from typing import Any, Dict, Optional

try:
    import requests as _requests
    _HAS_REQUESTS = True
except ImportError:
    _HAS_REQUESTS = False

# REAPER built-in action command IDs
ACTIONS = {
    "play":        1007,
    "stop":        1008,
    "pause":       1016,
    "record":      1013,
    "goto_start":  1041,
    "goto_end":    1042,
    "save":        40026,
    "undo":        40029,
    "redo":        40030,
    "loop_toggle": 1068,
    "metronome":   41745,
    "solo_all_off": 40340,
    "mute_all_off": 40339,
    "unarm_all":   40491,
}


class ReaperHTTPClient:
    """Thin HTTP client for REAPER's web control surface."""

    def __init__(self, url: str = "http://localhost:8080", password: Optional[str] = None):
        if not _HAS_REQUESTS:
            raise RuntimeError("Install 'requests' to use live REAPER control: pip install requests")
        self.base_url = url.rstrip("/")
        self.password = password
        self._session = _requests.Session()
        if password:
            self._session.auth = ("reaper", password)

    def ping(self) -> bool:
        """Check if REAPER HTTP server is reachable."""
        try:
            r = self._session.get(self.base_url, timeout=2)
            return r.status_code < 500
        except Exception:
            return False

    def action(self, action_id: int) -> Dict[str, Any]:
        """Trigger a REAPER action by command ID."""
        url = f"{self.base_url}/_/{action_id}"
        r = self._session.get(url, timeout=5)
        r.raise_for_status()
        return {"action_id": action_id, "status": "ok", "http_status": r.status_code}

    def named_action(self, name: str) -> Dict[str, Any]:
        """Trigger a named transport action."""
        if name not in ACTIONS:
            raise ValueError(f"Unknown action '{name}'. Available: {', '.join(ACTIONS)}")
        return self.action(ACTIONS[name])

    def get_tracks(self) -> Any:
        """Get track list from REAPER (requires REAPER HTTP API v2+)."""
        try:
            r = self._session.get(f"{self.base_url}/tracks", timeout=5)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("application/json"):
                return r.json()
            return {"raw": r.text[:500]}
        except Exception as e:
            raise RuntimeError(f"Could not fetch tracks: {e}")

    def get_state(self) -> Dict[str, Any]:
        """Get basic transport state."""
        try:
            r = self._session.get(f"{self.base_url}/", timeout=5)
            return {"reachable": r.status_code < 500, "url": self.base_url}
        except Exception:
            return {"reachable": False, "url": self.base_url}


def run_action(url: str, action_name: str, password: Optional[str] = None) -> Dict[str, Any]:
    client = ReaperHTTPClient(url, password)
    if not client.ping():
        raise RuntimeError(
            f"Cannot reach REAPER at {url}. "
            "Enable: REAPER > Preferences > Control/OSC/Web > Web browser interface"
        )
    return client.named_action(action_name)


def run_action_id(url: str, action_id: int, password: Optional[str] = None) -> Dict[str, Any]:
    client = ReaperHTTPClient(url, password)
    if not client.ping():
        raise RuntimeError(f"Cannot reach REAPER at {url}.")
    return client.action(action_id)
