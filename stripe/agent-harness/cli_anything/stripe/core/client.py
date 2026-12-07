"""Minimal Stripe REST client.

Talks to https://api.stripe.com directly with `requests`. Stripe takes
form-encoded bodies with bracket keys (`items[0][price]=price_1`), and
returns JSON. Errors come back as {"error": {"message", "code", "type"}}.
"""

from __future__ import annotations

import os
from typing import Any

API_BASE = "https://api.stripe.com"
ENV_API_KEY = "STRIPE_API_KEY"
PAGE_SIZE = 100


class StripeError(RuntimeError):
    def __init__(self, message: str, status: int, code: str | None = None,
                 type: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.type = type


def get_api_key() -> str:
    key = os.environ.get(ENV_API_KEY, "").strip()
    if not key:
        raise RuntimeError(
            f"{ENV_API_KEY} not set. Create a test key at "
            "https://dashboard.stripe.com/test/apikeys, then: "
            f"export {ENV_API_KEY}=sk_test_..."
        )
    return key


def encode_params(params: Any, prefix: str = "") -> list[tuple[str, str]]:
    """Flatten nested dicts/lists into Stripe's bracket form: objects in a
    list are indexed (items[0][price]), scalars use empty brackets (expand[])."""
    out: list[tuple[str, str]] = []
    if isinstance(params, dict):
        for k, v in params.items():
            key = f"{prefix}[{k}]" if prefix else str(k)
            out.extend(encode_params(v, key))
    elif isinstance(params, (list, tuple)):
        for i, v in enumerate(params):
            sub = f"{prefix}[{i}]" if isinstance(v, (dict, list, tuple)) else f"{prefix}[]"
            out.extend(encode_params(v, sub))
    elif params is None:
        pass
    elif isinstance(params, bool):
        out.append((prefix, "true" if params else "false"))
    else:
        out.append((prefix, str(params)))
    return out


class StripeClient:
    def __init__(self, api_key: str, base_url: str = API_BASE, session=None):
        if session is None:
            import requests

            session = requests.Session()
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.session = session

    def request(self, method: str, path: str, params: dict | None = None,
                idempotency_key: str | None = None) -> dict:
        method = method.upper()
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        kwargs: dict[str, Any] = {"headers": headers, "timeout": 30}
        encoded = encode_params(params or {})
        if method == "GET":
            kwargs["params"] = encoded
        else:
            kwargs["data"] = encoded

        try:
            resp = self.session.request(method, self.base_url + path, **kwargs)
        except OSError as e:  # requests.RequestException subclasses IOError
            raise StripeError(f"Could not reach Stripe: {e}", status=0) from e
        try:
            body = resp.json()
        except ValueError:
            body = None
        if resp.status_code >= 400:
            err = body.get("error", {}) if isinstance(body, dict) else {}
            raise StripeError(
                err.get("message") or f"Stripe returned HTTP {resp.status_code}",
                status=resp.status_code,
                code=err.get("code"),
                type=err.get("type"),
            )
        if not isinstance(body, (dict, list)):
            # 2xx but unreadable: the call may have worked, we can't tell.
            # Never read it as an empty success.
            raise StripeError(f"Stripe returned HTTP {resp.status_code} without a JSON body",
                              status=resp.status_code, code="bad_response")
        return body

    def list_all(self, path: str, params: dict | None = None,
                 limit: int | None = None) -> list[dict]:
        """Follow `has_more` pages. Stops early once `limit` rows collected."""
        rows: list[dict] = []
        query = dict(params or {})
        while True:
            page_size = PAGE_SIZE if limit is None else min(PAGE_SIZE, limit - len(rows))
            query["limit"] = page_size
            page = self.request("GET", path, query)
            data = page.get("data", [])
            rows.extend(data)
            if limit is not None and len(rows) >= limit:
                return rows[:limit]
            if not page.get("has_more") or not data:
                return rows
            query["starting_after"] = data[-1]["id"]
