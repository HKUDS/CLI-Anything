"""Vercel billing charges (FOCUS v1.3), read-only.
https://vercel.com/docs/rest-api/reference/endpoints/billing/list-focus-billing-charges

GET /v1/billing/charges?from=&to=[&teamId=]  → JSONL, one charge per line.
Charge days start at midnight America/Los_Angeles, so a month here is the LA
calendar month. from inclusive, to exclusive, ISO 8601 UTC, max 1 year.
503 billing_data_unavailable / billing_data_rate_limited and 429 → retryable.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from cli_anything.vercel.core.spendmodel import SpendError, dec, text

API_BASE = "https://api.vercel.com"
ENV_TOKEN = "VERCEL_TOKEN"
ENV_TEAM = "VERCEL_TEAM_ID"
LA = ZoneInfo("America/Los_Angeles")
TEAM = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def get_token() -> str:
    tok = os.environ.get(ENV_TOKEN, "").strip()
    if not tok:
        raise RuntimeError(f"{ENV_TOKEN} is not set. Create a token at https://vercel.com/account/tokens")
    return tok


def team_id(flag: str | None) -> str | None:
    t = flag or os.environ.get(ENV_TEAM, "").strip() or None
    if t is not None and not TEAM.match(t):
        raise ValueError(f"{t!r} is not a Vercel team id.")
    return t


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _when(value, what: str) -> datetime:
    s = text(value, what)
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise SpendError(f"{what} is {s!r}, not an ISO date-time") from None
    if dt.tzinfo is None:
        raise SpendError(f"{what} is {s!r}, no time zone")
    return dt


class VercelClient:
    def __init__(self, token: str, base_url: str = API_BASE, session=None):
        if session is None:
            import requests

            session = requests.Session()
        self.token = token
        self.base_url = base_url.rstrip("/")
        self.session = session

    def charges(self, start: datetime, end: datetime, team: str | None) -> list[dict]:
        params = {"from": _iso(start), "to": _iso(end)}
        if team:
            params["teamId"] = team
        try:
            resp = self.session.get(self.base_url + "/v1/billing/charges", params=params, timeout=120,
                                    headers={"Authorization": f"Bearer {self.token}",
                                             "Accept-Encoding": "gzip"})
        except OSError as e:
            raise SpendError(f"Could not reach Vercel: {type(e).__name__}", code="network",
                             retryable=True) from None
        if resp.status_code >= 400:
            try:
                body = json.loads(resp.text)
            except ValueError:
                body = None
            err = body.get("error") if isinstance(body, dict) else None
            err = err if isinstance(err, dict) else {}
            code = err.get("code") or str(resp.status_code)
            wait = resp.headers.get("Retry-After") if hasattr(resp, "headers") else None
            raise SpendError(f"Vercel HTTP {resp.status_code} {code}: {err.get('message') or 'no message'}"
                             + (f" Retry after {wait}s." if wait else ""),
                             code=code, retryable=resp.status_code in (429, 500, 502, 503, 504))
        rows = []
        for n, line in enumerate(resp.text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line, parse_float=Decimal)
            except ValueError:
                raise SpendError(f"charges line {n} is not JSON") from None
            if not isinstance(row, dict):
                raise SpendError(f"charges line {n} is not an object")
            rows.append(row)
        return rows


def to_rows(charges: list[dict], start: datetime, end: datetime):
    """(item, amount, project, currency) per charge. BilledCost = what Vercel invoices."""
    out = []
    for c in charges:
        when = _when(c.get("ChargePeriodStart"), "ChargePeriodStart")
        if not start <= when < end:
            raise SpendError(f"charge dated {_iso(when)} outside {_iso(start)}..{_iso(end)}")
        tags = c.get("Tags")
        # Tags is an object per the schema. Anything else: no project, never parsed.
        project = tags.get("ProjectName") if isinstance(tags, dict) else None
        out.append((f"sku:{text(c.get('SkuId'), 'SkuId')}",
                    dec(c.get("BilledCost"), "BilledCost"),
                    project if isinstance(project, str) and project else None,
                    text(c.get("BillingCurrency"), "BillingCurrency").upper()))
    return out


def la_bounds(month: str) -> tuple[datetime, datetime]:
    y, m = (int(x) for x in month.split("-"))
    return (datetime(y, m, 1, tzinfo=LA),
            datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=LA))
