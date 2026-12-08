"""Shopify Admin GraphQL API. https://shopify.dev/docs/api/admin-graphql

POST https://{store}/admin/api/{version}/graphql.json, header X-Shopify-Access-Token.
Version pinned: a retired version silently falls forward, so never "latest".
Money: MoneyBag shopMoney {amount currencyCode}, amount a decimal string.
refundCreate needs @idempotent(key:) since 2026-04.
"""

from __future__ import annotations

import os
import re
from decimal import Decimal

from cli_anything.shopify.core.storeguard import Outcome

API_VERSION = "2026-10"
ENV_STORE = "SHOPIFY_STORE"
ENV_TOKEN = "SHOPIFY_ACCESS_TOKEN"
STORE = re.compile(r"^[a-z0-9][a-z0-9-]*\.myshopify\.com$")
# Top-level GraphQL errors that mean "not executed": safe to call failed.
NOT_RUN = {"THROTTLED", "ACCESS_DENIED", "BAD_REQUEST", "GRAPHQL_PARSE_FAILED", "GRAPHQL_VALIDATION_FAILED"}


class ShopifyError(RuntimeError):
    def __init__(self, message: str, code: str | None = None, retryable: bool = False):
        super().__init__(message)
        self.code, self.retryable = code, retryable


def get_store() -> str:
    store = os.environ.get(ENV_STORE, "").strip().lower()
    if not STORE.match(store):
        raise RuntimeError(f"{ENV_STORE} must be your-store.myshopify.com, got {store!r}.")
    return store


def get_token() -> str:
    tok = os.environ.get(ENV_TOKEN, "").strip()
    if not tok:
        raise RuntimeError(f"{ENV_TOKEN} is not set. Make a custom app in the Shopify admin and copy its "
                           "Admin API access token.")
    return tok


def gid(kind: str, value: str) -> str:
    """Accept 123 or gid://shopify/Kind/123."""
    value = str(value)
    if value.startswith("gid://shopify/"):
        if not value.startswith(f"gid://shopify/{kind}/"):
            raise ValueError(f"{value} is not a {kind} id")
        return value
    if not value.isdigit():
        raise ValueError(f"{value!r} is not a {kind} id")
    return f"gid://shopify/{kind}/{value}"


class ShopifyClient:
    def __init__(self, store: str, token: str, session=None):
        if session is None:
            import requests

            session = requests.Session()
        self.url = f"https://{store}/admin/api/{API_VERSION}/graphql.json"
        self.token = token
        self.session = session

    def _post(self, query: str, variables: dict) -> tuple[int, dict | None]:
        resp = self.session.post(self.url, json={"query": query, "variables": variables}, timeout=60,
                                 headers={"X-Shopify-Access-Token": self.token,
                                          "Content-Type": "application/json"})
        try:
            data = resp.json(parse_float=Decimal)
        except ValueError:
            data = None
        return resp.status_code, data if isinstance(data, dict) else None

    def query(self, query: str, variables: dict | None = None) -> dict:
        """Read. Any error → ShopifyError."""
        try:
            status, data = self._post(query, variables or {})
        except OSError as e:
            raise ShopifyError(f"Could not reach Shopify: {type(e).__name__}", "network", True) from None
        if status >= 400 or data is None:
            raise ShopifyError(f"Shopify HTTP {status}", str(status), status == 429 or status >= 500)
        if data.get("errors"):
            codes = {(e.get("extensions") or {}).get("code") for e in data["errors"] if isinstance(e, dict)}
            raise ShopifyError("Shopify: " + "; ".join(str(e.get("message")) for e in data["errors"]
                                                       if isinstance(e, dict)),
                               ",".join(sorted(c for c in codes if c)) or None, "THROTTLED" in codes)
        if not isinstance(data.get("data"), dict):
            raise ShopifyError("Shopify reply has no data")
        return data["data"]

    def mutate(self, query: str, variables: dict, field: str) -> dict:
        """Write. Store refused (4xx, userErrors, pre-execution error) → Outcome failed.
        Network, 5xx, bad reply, other errors → Outcome unknown."""
        try:
            status, data = self._post(query, variables)
        except OSError as e:
            raise Outcome("unknown", f"Network error: {type(e).__name__}.", "network") from None
        if status >= 500 or data is None:
            raise Outcome("unknown", f"Shopify HTTP {status}, no usable reply.", str(status))
        if status >= 400:
            raise Outcome("failed", f"Shopify HTTP {status}.", str(status), status == 429)
        if data.get("errors"):
            codes = {(e.get("extensions") or {}).get("code") for e in data["errors"] if isinstance(e, dict)}
            msg = "; ".join(str(e.get("message")) for e in data["errors"] if isinstance(e, dict))
            state = "failed" if codes and codes <= NOT_RUN else "unknown"
            raise Outcome(state, f"Shopify: {msg}.", ",".join(sorted(c for c in codes if c)) or None)
        payload = (data.get("data") or {}).get(field)
        if not isinstance(payload, dict):
            raise Outcome("unknown", f"Shopify reply has no {field}.")
        errs = payload.get("userErrors") or []
        if errs:
            raise Outcome("failed", "Shopify refused: " + "; ".join(
                f"{'.'.join(map(str, e.get('field') or []))} {e.get('message')}".strip() for e in errs),
                ",".join(str(e.get("code")) for e in errs if e.get("code")) or None)
        return payload


def pages(client: ShopifyClient, query: str, path: str, limit: int, variables: dict | None = None) -> list:
    """Follow pageInfo.endCursor on data[path] until limit nodes."""
    out, after = [], None
    while len(out) < limit:
        data = client.query(query, {**(variables or {}), "first": min(250, limit - len(out)), "after": after})
        conn = data.get(path)
        if not isinstance(conn, dict) or not isinstance(conn.get("nodes"), list):
            raise ShopifyError(f"Shopify reply has no {path}.nodes")
        out.extend(conn["nodes"])
        info = conn.get("pageInfo") or {}
        if not info.get("hasNextPage") or not conn["nodes"]:
            break
        after = info.get("endCursor")
    return out[:limit]
