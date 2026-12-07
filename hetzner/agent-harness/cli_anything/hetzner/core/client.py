"""Minimal Hetzner Cloud API client.

Base https://api.hetzner.cloud/v1, `Authorization: Bearer <token>`, JSON.
Errors: {"error": {"code", "message", "details"}}.
Lists page with `page` / `per_page` (max 50) and `meta.pagination.next_page`.
Spec: https://docs.hetzner.cloud/cloud.spec.json
"""

from __future__ import annotations

import os

API_BASE = "https://api.hetzner.cloud/v1"
ENV_TOKEN = "HCLOUD_TOKEN"
PER_PAGE = 50


class HetznerError(RuntimeError):
    def __init__(self, message: str, code: str | None = None, status: int | None = None,
                 details: dict | None = None):
        super().__init__(f"{code}: {message}" if code else message)
        self.code = code
        self.status = status
        self.details = details or {}


def get_token() -> str:
    tok = os.environ.get(ENV_TOKEN, "").strip()
    if not tok:
        raise RuntimeError(
            f"{ENV_TOKEN} not set. Create a token in Hetzner Console: "
            f"Project > Security > API Tokens. Then: export {ENV_TOKEN}=..."
        )
    return tok


class HetznerClient:
    def __init__(self, token: str, base_url: str = API_BASE, session=None):
        if session is None:
            import requests

            session = requests.Session()
        self.token = token
        self.base_url = base_url.rstrip("/")
        self.session = session

    def request(self, method: str, path: str, params: dict | None = None,
                body: dict | None = None) -> dict:
        kw = {"headers": {"Authorization": f"Bearer {self.token}"}, "timeout": 60}
        if params is not None:
            kw["params"] = params
        if body is not None:
            kw["json"] = body
        try:
            resp = self.session.request(method.upper(), self.base_url + path, **kw)
        except OSError as e:  # requests.RequestException subclasses IOError
            raise HetznerError(f"Could not reach Hetzner: {e}", code="network") from e
        try:
            data = resp.json()
        except ValueError:
            data = None
        if resp.status_code >= 400:
            err = (data or {}).get("error") or {} if isinstance(data, dict) else {}
            raise HetznerError(err.get("message") or f"Hetzner returned HTTP {resp.status_code}",
                               code=err.get("code"), status=resp.status_code,
                               details=err.get("details"))
        if isinstance(data, dict):
            return data
        if resp.status_code == 204:
            return {}
        # 2xx but not a JSON object: the call may have worked, we can't tell.
        raise HetznerError(f"Hetzner returned HTTP {resp.status_code} without a JSON body",
                           code="bad_response", status=resp.status_code)

    def list_all(self, path: str, key: str, params: dict | None = None) -> list[dict]:
        rows: list[dict] = []
        page = 1
        while page:
            q = {**(params or {}), "per_page": PER_PAGE, "page": page}
            data = self.request("GET", path, params=q)
            items = data.get(key)
            if not isinstance(items, list):
                raise HetznerError(f"Hetzner {path} page {page} has no {key} list. "
                                   "Refusing to treat it as empty.", code="bad_response")
            rows.extend(items)
            pag = (data.get("meta") or {}).get("pagination")
            if not isinstance(pag, dict) or "next_page" not in pag:
                if len(items) >= PER_PAGE:  # a full page with no paging info: more may exist
                    raise HetznerError(f"Hetzner {path} page {page} is full but has no pagination. "
                                       "Refusing to treat it as the whole list.", code="bad_response")
                return rows
            page = pag["next_page"]
        return rows
