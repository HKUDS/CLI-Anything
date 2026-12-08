"""OpenAI Costs API, read-only. https://platform.openai.com/docs/api-reference/usage/costs

GET /v1/organization/costs needs an Admin key (sk-admin-...), not a project key.
bucket_width: only 1d. limit: 1..180 buckets per page. Pages via next_page.
Amounts arrive as JSON numbers: parsed straight to Decimal, never float.
"""

from __future__ import annotations

import os
from datetime import datetime
from decimal import Decimal

from cli_anything.openai_billing.core.spendmodel import SpendError, dec, text

API_BASE = "https://api.openai.com/v1"
ENV_KEY = "OPENAI_ADMIN_KEY"
MAX_PAGES = 100


def get_key() -> str:
    key = os.environ.get(ENV_KEY, "").strip()
    if not key:
        raise RuntimeError(f"{ENV_KEY} is not set. Create an Admin key at "
                           "https://platform.openai.com/settings/organization/admin-keys")
    return key


class OpenAIClient:
    def __init__(self, key: str, base_url: str = API_BASE, session=None):
        if session is None:
            import requests

            session = requests.Session()
        self.key = key
        self.base_url = base_url.rstrip("/")
        self.session = session

    def get(self, path: str, params: dict) -> dict:
        try:
            resp = self.session.get(self.base_url + path, params=params, timeout=60,
                                    headers={"Authorization": f"Bearer {self.key}"})
        except OSError as e:  # requests.RequestException is an IOError
            raise SpendError(f"Could not reach OpenAI: {type(e).__name__}", code="network",
                             retryable=True) from None
        try:
            data = resp.json(parse_float=Decimal)
        except ValueError:
            data = None
        if resp.status_code >= 400:
            err = (data or {}).get("error") if isinstance(data, dict) else None
            msg = (err or {}).get("message") if isinstance(err, dict) else None
            hint = " An Admin key is required (sk-admin-...)." if resp.status_code in (401, 403) else ""
            code = err.get("code") if isinstance(err, dict) else None
            raise SpendError(f"OpenAI HTTP {resp.status_code}: {msg or 'no message'}.{hint}",
                             code=str(code or resp.status_code),
                             retryable=resp.status_code == 429 or resp.status_code >= 500)
        if not isinstance(data, dict):
            raise SpendError(f"OpenAI HTTP {resp.status_code} with no JSON object", code="bad_reply")
        return data


def cost_results(client: OpenAIClient, start: datetime, end: datetime) -> list[dict]:
    """Every result row of every daily bucket in [start, end), all pages."""
    params = {"start_time": int(start.timestamp()), "end_time": int(end.timestamp()),
              "bucket_width": "1d", "group_by": ["project_id", "line_item"], "limit": 31}
    rows: list[dict] = []
    for _ in range(MAX_PAGES):
        page = client.get("/organization/costs", params)
        data = page.get("data")
        if not isinstance(data, list):
            raise SpendError("costs reply has no data list")
        for bucket in data:
            results = bucket.get("results") if isinstance(bucket, dict) else None
            if not isinstance(results, list):
                raise SpendError("costs bucket has no results list")
            rows.extend(results)
        more = page.get("has_more")
        if more is False:
            return rows
        if more is not True:
            raise SpendError(f"costs reply has_more is {more!r}, not true/false")
        params["page"] = text(page.get("next_page"), "costs next_page")
    raise SpendError(f"costs reply still had more pages after {MAX_PAGES}. Refusing a partial total.")


def to_rows(results: list[dict]):
    """(item, amount, project, currency) per result. No amount → error, never $0."""
    out = []
    for r in results:
        if not isinstance(r, dict):
            raise SpendError(f"costs result is {type(r).__name__}, not an object")
        amount = r.get("amount")
        if not isinstance(amount, dict):
            raise SpendError(f"costs result has no amount: {r!r}")
        line_item = r.get("line_item")
        project = r.get("project_id")
        out.append((f"line_item:{line_item if line_item is not None else 'none'}",
                    dec(amount.get("value"), "costs amount.value"),
                    text(project, "costs project_id") if project is not None else None,
                    text(amount.get("currency"), "costs amount.currency").upper()))
    return out
