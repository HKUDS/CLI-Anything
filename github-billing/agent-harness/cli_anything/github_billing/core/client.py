"""GitHub enhanced billing usage, read-only. https://docs.github.com/en/rest/billing/usage

GET /organizations/{org}/settings/billing/usage?year&month   (org admin)
GET /users/{username}/settings/billing/usage?year&month      (the user)
Only on the enhanced billing platform. No pagination. Amounts in USD
(the reply has no currency field). netAmount = after discounts.
"""

from __future__ import annotations

import os
import re
from decimal import Decimal

from cli_anything.github_billing.core.spendmodel import SpendError, dec, text

API_BASE = "https://api.github.com"
API_VERSION = "2026-03-10"
ENV_KEY = "GITHUB_TOKEN"
LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


def get_token() -> str:
    tok = os.environ.get(ENV_KEY, "").strip()
    if not tok:
        raise RuntimeError(f"{ENV_KEY} is not set. Use a token of an org admin (org usage) "
                           "or of the user (user usage).")
    return tok


def usage_path(org: str | None, user: str | None) -> str:
    if bool(org) == bool(user):
        raise ValueError("Pass exactly one of --org or --user.")
    name = org or user
    if not LOGIN.match(name):
        raise ValueError(f"{name!r} is not a GitHub login.")
    return f"/organizations/{name}/settings/billing/usage" if org else f"/users/{name}/settings/billing/usage"


class GitHubClient:
    def __init__(self, token: str, base_url: str = API_BASE, session=None):
        if session is None:
            import requests

            session = requests.Session()
        self.token = token
        self.base_url = base_url.rstrip("/")
        self.session = session

    def get(self, path: str, params: dict) -> dict:
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": API_VERSION}
        try:
            resp = self.session.get(self.base_url + path, params=params, headers=headers, timeout=60)
        except OSError as e:
            raise SpendError(f"Could not reach GitHub: {type(e).__name__}", code="network",
                             retryable=True) from None
        try:
            data = resp.json(parse_float=Decimal)
        except ValueError:
            data = None
        if resp.status_code >= 400:
            msg = data.get("message") if isinstance(data, dict) else None
            if _rate_limited(resp, msg):
                wait = resp.headers.get("retry-after") or resp.headers.get("x-ratelimit-reset")
                raise SpendError(f"GitHub rate limit (HTTP {resp.status_code}): {msg or 'no message'}. "
                                 f"Wait{' (retry-after / reset: ' + wait + ')' if wait else ''}, then retry.",
                                 code="rate_limited", retryable=True)
            hint = ""
            if resp.status_code in (403, 404):
                hint = (" Billing usage needs the enhanced billing platform, and for an org a token "
                        "of an org admin.")
            raise SpendError(f"GitHub HTTP {resp.status_code}: {msg or 'no message'}.{hint}",
                             code=str(resp.status_code),
                             retryable=resp.status_code == 429 or resp.status_code >= 500)
        if not isinstance(data, dict):
            raise SpendError(f"GitHub HTTP {resp.status_code} with no JSON object", code="bad_reply")
        return data


def _rate_limited(resp, msg) -> bool:
    """GitHub throttles with 403 or 429: x-ratelimit-remaining 0 (primary),
    retry-after or a "rate limit" message (secondary)."""
    if resp.status_code not in (403, 429):
        return False
    h = getattr(resp, "headers", None) or {}
    return (h.get("x-ratelimit-remaining") == "0" or "retry-after" in h
            or "rate limit" in (msg or "").lower())


def usage_items(client: GitHubClient, path: str, month: str) -> list[dict]:
    y, m = (int(x) for x in month.split("-"))
    data = client.get(path, {"year": y, "month": m})
    items = data.get("usageItems")
    if not isinstance(items, list):
        raise SpendError("usage reply has no usageItems list")
    return items


def to_rows(items: list[dict], month: str):
    """(item, amount, project, currency) per usage item. USD: GitHub bills in USD."""
    out = []
    for it in items:
        if not isinstance(it, dict):
            raise SpendError(f"usage item is {type(it).__name__}, not an object")
        day = text(it.get("date"), "usage item date")
        if not day.startswith(month):
            raise SpendError(f"usage item dated {day} in a reply for {month}")
        repo = it.get("repositoryName")
        out.append((f"sku:{text(it.get('product'), 'usage item product')}/{text(it.get('sku'), 'usage item sku')}",
                    dec(it.get("netAmount"), "usage item netAmount"),
                    text(repo, "usage item repositoryName") if repo else None,
                    "USD"))
    return out
