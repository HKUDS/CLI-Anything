"""WooCommerce REST API v3. https://developer.woocommerce.com/docs/apis/rest-api/

{store}/wp-json/wc/v3/..., HTTP Basic (consumer key / secret) over HTTPS only:
keys in a query string end up in logs, and plain HTTP would send them in clear.
Money: decimal strings, 2 dp. Pages: per_page (10 default), X-WP-TotalPages.
Every page of one list uses the same per_page: page N is rows (N-1)*per_page on.
Writes don't follow redirects: requests turns a redirected POST into a GET.
No idempotency keys: the open-attempt rule in storeguard.py is the only
guard against a double write.
"""

from __future__ import annotations

import os
from decimal import Decimal
from urllib.parse import urlparse

from cli_anything.woocommerce.core.storeguard import Outcome

ENV_URL = "WOOCOMMERCE_URL"
ENV_KEY = "WOOCOMMERCE_KEY"
ENV_SECRET = "WOOCOMMERCE_SECRET"
PER_PAGE = 100


class WooError(RuntimeError):
    def __init__(self, message: str, code: str | None = None, retryable: bool = False):
        super().__init__(message)
        self.code, self.retryable = code, retryable


def get_store() -> tuple[str, str]:
    """(base url, store name for test_stores = host)."""
    raw = os.environ.get(ENV_URL, "").strip().rstrip("/")
    u = urlparse(raw)
    if u.scheme != "https" or not u.hostname or u.query or u.fragment or u.username:
        raise RuntimeError(f"{ENV_URL} must be the https:// address of your store, got {raw!r}. "
                           "Plain http would send the API keys in clear.")
    return raw, u.hostname.lower()


def get_keys() -> tuple[str, str]:
    k, s = os.environ.get(ENV_KEY, "").strip(), os.environ.get(ENV_SECRET, "").strip()
    if not k or not s:
        raise RuntimeError(f"{ENV_KEY} and {ENV_SECRET} must both be set. WooCommerce → Settings → "
                           "Advanced → REST API → Add key.")
    return k, s


def num(value: str | int) -> int:
    if not str(value).isdigit():
        raise ValueError(f"{value!r} is not an id")
    return int(value)


class WooClient:
    def __init__(self, base: str, key: str, secret: str, session=None):
        if session is None:
            import requests

            session = requests.Session()
        self.base = base.rstrip("/") + "/wp-json/wc/v3"
        self.auth = (key, secret)
        self.session = session

    def _call(self, method: str, path: str, params=None, body=None):
        resp = self.session.request(method, self.base + path, params=params, json=body, auth=self.auth,
                                    timeout=60, allow_redirects=method == "GET")
        try:
            data = resp.json(parse_float=Decimal)
        except ValueError:
            data = None
        return resp, data

    def get(self, path: str, params: dict | None = None):
        try:
            resp, data = self._call("GET", path, params)
        except OSError as e:
            raise WooError(f"Could not reach the store: {type(e).__name__}", "network", True) from None
        if resp.status_code >= 400 or data is None:
            msg = data.get("message") if isinstance(data, dict) else None
            code = data.get("code") if isinstance(data, dict) else None
            raise WooError(f"WooCommerce HTTP {resp.status_code}: {msg or 'no JSON reply'}",
                           code or str(resp.status_code), resp.status_code == 429 or resp.status_code >= 500)
        return resp, data

    def list_all(self, path: str, params: dict, limit: int) -> list:
        out, page, per_page = [], 1, min(PER_PAGE, limit)
        while len(out) < limit:
            resp, data = self.get(path, {**params, "per_page": per_page, "page": page})
            if not isinstance(data, list):
                raise WooError(f"{path} reply is not a list")
            out.extend(data)
            total = resp.headers.get("X-WP-TotalPages")
            if not data or not total or page >= int(total):
                break
            page += 1
        return out[:limit]

    def write(self, method: str, path: str, body: dict) -> dict:
        """Store refused (4xx with a JSON error) → Outcome failed. Network, 5xx,
        non-JSON → Outcome unknown."""
        try:
            resp, data = self._call(method, path, body=body)
        except OSError as e:
            raise Outcome("unknown", f"Network error: {type(e).__name__}.", "network") from None
        if 300 <= resp.status_code < 400:
            raise Outcome("failed", f"Store answered HTTP {resp.status_code}, a redirect to "
                          f"{resp.headers.get('Location') or 'another address'}. Nothing was sent on. "
                          f"Set WOOCOMMERCE_URL to the address it redirects to.", "redirect")
        if resp.status_code >= 500 or not isinstance(data, dict):
            raise Outcome("unknown", f"WooCommerce HTTP {resp.status_code}, no usable reply.",
                          str(resp.status_code))
        if resp.status_code >= 400:
            raise Outcome("failed", f"WooCommerce refused: {data.get('message') or resp.status_code}.",
                          data.get("code") or str(resp.status_code))
        return data
