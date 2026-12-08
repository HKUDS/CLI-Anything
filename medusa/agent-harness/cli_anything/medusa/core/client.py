"""Medusa v2 Admin API. https://docs.medusajs.com/api/admin

{backend}/admin/..., secret API key as `Authorization: Basic <token>`.
HTTPS, or http only for localhost. Amounts in major units (v2: $10.00 = 10).
Lists: limit / offset / count. Refund body takes `idempotency_key`.
Writes don't follow redirects: requests turns a redirected POST into a GET.
"""

from __future__ import annotations

import os
import re
from decimal import Decimal
from urllib.parse import urlparse

from cli_anything.medusa.core.storeguard import Outcome

ENV_URL = "MEDUSA_URL"
ENV_KEY = "MEDUSA_API_KEY"
LOCAL = {"localhost", "127.0.0.1", "::1"}
ID = re.compile(r"^[A-Za-z0-9_]{1,80}$")


class MedusaError(RuntimeError):
    def __init__(self, message: str, code: str | None = None, retryable: bool = False):
        super().__init__(message)
        self.code, self.retryable = code, retryable


def get_store() -> tuple[str, str]:
    raw = os.environ.get(ENV_URL, "").strip().rstrip("/")
    u = urlparse(raw)
    if not u.hostname or u.query or u.fragment or u.username or (u.path not in ("", "/")) or \
            not (u.scheme == "https" or (u.scheme == "http" and u.hostname in LOCAL)):
        raise RuntimeError(f"{ENV_URL} must be your Medusa backend, https:// (http only for localhost), "
                           f"got {raw!r}.")
    return raw, u.netloc.lower()


def get_key() -> str:
    k = os.environ.get(ENV_KEY, "").strip()
    if not k:
        raise RuntimeError(f"{ENV_KEY} is not set. Medusa Admin → Settings → Secret API Keys.")
    return k


def mid(value: str) -> str:
    if not ID.match(str(value)):
        raise ValueError(f"{value!r} is not a Medusa id")
    return str(value)


class MedusaClient:
    def __init__(self, base: str, key: str, session=None):
        if session is None:
            import requests

            session = requests.Session()
        self.base = base.rstrip("/") + "/admin"
        self.key = key
        self.session = session

    def _call(self, method, path, params=None, body=None):
        resp = self.session.request(method, self.base + path, params=params, json=body, timeout=60,
                                    headers={"Authorization": f"Basic {self.key}"},
                                    allow_redirects=method == "GET")
        try:
            data = resp.json(parse_float=Decimal)
        except ValueError:
            data = None
        return resp, data if isinstance(data, dict) else None

    def get(self, path: str, params: dict | None = None) -> dict:
        try:
            resp, data = self._call("GET", path, params)
        except OSError as e:
            raise MedusaError(f"Could not reach Medusa: {type(e).__name__}", "network", True) from None
        if resp.status_code >= 400 or data is None:
            msg = (data or {}).get("message")
            raise MedusaError(f"Medusa HTTP {resp.status_code}: {msg or 'no JSON reply'}",
                              (data or {}).get("type") or str(resp.status_code),
                              resp.status_code == 429 or resp.status_code >= 500)
        return data

    def list_all(self, path: str, key: str, params: dict, limit: int) -> list:
        out = []
        while len(out) < limit:
            data = self.get(path, {**params, "limit": min(100, limit - len(out)), "offset": len(out)})
            rows = data.get(key)
            if not isinstance(rows, list):
                raise MedusaError(f"{path} reply has no {key} list")
            out.extend(rows)
            if not rows or len(out) >= int(data.get("count") or 0):
                break
        return out[:limit]

    def write(self, path: str, body: dict) -> dict:
        """4xx with a JSON error → Outcome failed. Network, 5xx, non-JSON → unknown."""
        try:
            resp, data = self._call("POST", path, body=body)
        except OSError as e:
            raise Outcome("unknown", f"Network error: {type(e).__name__}.", "network") from None
        if 300 <= resp.status_code < 400:
            raise Outcome("failed", f"Medusa answered HTTP {resp.status_code}, a redirect to "
                          f"{resp.headers.get('Location') or 'another address'}. Nothing was sent on. "
                          f"Set MEDUSA_URL to the address it redirects to.", "redirect")
        if resp.status_code >= 500 or data is None:
            raise Outcome("unknown", f"Medusa HTTP {resp.status_code}, no usable reply.", str(resp.status_code))
        if resp.status_code >= 400:
            raise Outcome("failed", f"Medusa refused: {data.get('message') or resp.status_code}.",
                          data.get("type") or str(resp.status_code))
        return data
