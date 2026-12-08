"""Unit tests with a fake HTTP session. No network, no token."""

import json
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from click.testing import CliRunner

from cli_anything.vercel import vercel_cli as cli_mod
from cli_anything.vercel.core.client import VercelClient, la_bounds, team_id, to_rows
from cli_anything.vercel.core.spendmodel import SpendError

TOKEN = "vc_SECRET123"


class FakeResp:
    def __init__(self, status, text, headers=None):
        self.status_code = status
        self.text = text
        self.headers = headers or {}


class FakeSession:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def get(self, url, params=None, timeout=None, headers=None):
        self.calls.append({"url": url, "params": dict(params or {}), "headers": headers})
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def charge(cost, sku="fn_duration", project="web", day="2026-11-03T08:00:00Z", cur="USD", tags=None):
    return {"BilledCost": cost, "BillingCurrency": cur, "ChargePeriodStart": day,
            "ChargePeriodEnd": day, "ServiceName": "Functions", "SkuId": sku,
            "Tags": tags if tags is not None else ({"ProjectName": project, "ProjectId": "prj_1"} if project else {})}


def jsonl(*rows):
    return FakeResp(200, "\n".join(json.dumps(r) for r in rows) + "\n")


START, END = la_bounds("2026-11")


def test_la_bounds_follow_dst():
    s, e = la_bounds("2026-11")
    assert s.astimezone(timezone.utc) == datetime(2026, 11, 1, 7, tzinfo=timezone.utc)   # PDT
    assert e.astimezone(timezone.utc) == datetime(2026, 12, 1, 8, tzinfo=timezone.utc)   # PST


def test_request_shape():
    s = FakeSession(jsonl())
    VercelClient(TOKEN, session=s).charges(START, END, "team_abc")
    c = s.calls[0]
    assert c["url"] == "https://api.vercel.com/v1/billing/charges"
    assert c["params"] == {"from": "2026-11-01T07:00:00Z", "to": "2026-12-01T08:00:00Z", "teamId": "team_abc"}
    assert c["headers"]["Authorization"] == f"Bearer {TOKEN}"


def test_jsonl_parsed_as_decimal():
    s = FakeSession(FakeResp(200, '{"BilledCost": 0.1}\n\n{"BilledCost": 0.2}\n'))
    rows = VercelClient(TOKEN, session=s).charges(START, END, None)
    assert sum(r["BilledCost"] for r in rows) == Decimal("0.3")


@pytest.mark.parametrize("text", ['{"BilledCost": 1}\nnot json\n', '[1, 2]\n'])
def test_bad_jsonl_is_an_error(text):
    with pytest.raises(SpendError):
        VercelClient(TOKEN, session=FakeSession(FakeResp(200, text))).charges(START, END, None)


def test_rows_project_from_tags_object_only():
    rows = to_rows([charge(1), charge("2.5", project=None), charge(3, tags="[object Object]"),
                    charge(4, tags={"ProjectName": ""})], START, END)
    assert [(r[0], r[1], r[2]) for r in rows] == [("sku:fn_duration", 1, "web"),
                                                  ("sku:fn_duration", Decimal("2.5"), None),
                                                  ("sku:fn_duration", 3, None),
                                                  ("sku:fn_duration", 4, None)]


@pytest.mark.parametrize("bad", [
    {k: v for k, v in charge(1).items() if k != "BilledCost"},
    {**charge(1), "BilledCost": None},
    {**charge(1), "SkuId": ""},
    {**charge(1), "ChargePeriodStart": "2026-10-31T07:00:00Z"},     # LA Oct 31
    {**charge(1), "ChargePeriodStart": "2026-12-01T08:00:00Z"},     # LA Dec 1
    {**charge(1), "ChargePeriodStart": "yesterday"},
])
def test_bad_charge_is_an_error(bad):
    with pytest.raises(SpendError):
        to_rows([bad], START, END)


@pytest.mark.parametrize("status,body,retryable", [
    (503, '{"error": {"code": "billing_data_unavailable", "message": "later"}}', True),
    (429, '{"error": {"code": "rate_limited"}}', True),
    (403, '{"error": {"code": "forbidden", "message": "no"}}', False),
    (500, "<html>", True),
])
def test_http_errors(status, body, retryable):
    s = FakeSession(FakeResp(status, body, {"Retry-After": "30"}))
    with pytest.raises(SpendError) as e:
        VercelClient(TOKEN, session=s).charges(START, END, None)
    assert e.value.retryable is retryable
    if status == 503:
        assert e.value.code == "billing_data_unavailable" and "30s" in str(e.value)


def test_network_error_never_shows_token():
    s = FakeSession(OSError(f"reset {TOKEN}"))
    with pytest.raises(SpendError) as e:
        VercelClient(TOKEN, session=s).charges(START, END, None)
    assert TOKEN not in str(e.value) and e.value.retryable


def test_team_id_check(monkeypatch):
    monkeypatch.setenv("VERCEL_TEAM_ID", "team_env")
    assert team_id(None) == "team_env" and team_id("team_flag") == "team_flag"
    with pytest.raises(ValueError):
        team_id("team&x=1")


# ── CLI ──────────────────────────────────────────────────────────────


@pytest.fixture
def fake(monkeypatch):
    sess = FakeSession()
    monkeypatch.setenv("VERCEL_TOKEN", TOKEN)
    monkeypatch.delenv("VERCEL_TEAM_ID", raising=False)
    monkeypatch.setattr(cli_mod, "_client_factory", lambda tok: VercelClient(tok, session=sess))
    monkeypatch.setattr(cli_mod, "_now", lambda: datetime(2026, 12, 8, tzinfo=timezone.utc))
    return sess


def run(*args):
    return CliRunner().invoke(cli_mod.cli, ["--json", *args])


def test_spend_month(fake):
    fake.replies += [jsonl(charge(1.25), charge(0.75), charge(5, sku="pro_seat", project=None),
                           charge(-1, sku="pro_seat", project=None))]
    r = run("spend", "month", "--month", "2026-11")
    assert r.exit_code == 0, r.output
    assert json.loads(r.output) == {
        "month": "2026-11", "currency": "USD", "complete": True, "estimate": False, "total": "6.00",
        "period_tz": "America/Los_Angeles", "team": None,
        "lines": [{"item": "sku:fn_duration", "amount": "2.00", "project": "web"},
                  {"item": "sku:pro_seat", "amount": "4", "project": None}]}


def test_default_month_is_la_month(fake, monkeypatch):
    # 2026-12-01 05:00 UTC is still Nov 30 in LA.
    monkeypatch.setattr(cli_mod, "_now", lambda: datetime(2026, 12, 1, 5, tzinfo=timezone.utc))
    fake.replies += [jsonl()]
    out = json.loads(run("spend", "month").output)
    assert out["month"] == "2026-11" and out["complete"] is False


def test_utc_month_before_la_month_starts_is_empty_not_error(fake, monkeypatch):
    """devfinance asks for the UTC month. Its first 7-8 h are still last month in LA."""
    monkeypatch.setattr(cli_mod, "_now", lambda: datetime(2026, 12, 1, 5, tzinfo=timezone.utc))
    r = run("spend", "month", "--month", "2026-12")
    out = json.loads(r.output)
    assert r.exit_code == 0 and out["total"] == "0" and out["lines"] == [] and out["complete"] is False
    assert not fake.calls
    assert run("spend", "month", "--month", "2027-01").exit_code == 1


def test_other_currency_refused(fake):
    fake.replies += [jsonl(charge(1, cur="EUR"))]
    r = run("spend", "month", "--month", "2026-11")
    assert r.exit_code == 1 and "mixes currencies" in json.loads(r.output)["error"]


def test_bad_month_and_future(fake):
    assert run("spend", "month", "--month", "2026-1").exit_code == 1
    assert run("spend", "month", "--month", "2027-01").exit_code == 1
    assert not fake.calls


def test_missing_token(monkeypatch):
    monkeypatch.delenv("VERCEL_TOKEN", raising=False)
    r = run("spend", "month")
    assert r.exit_code == 1 and "VERCEL_TOKEN" in json.loads(r.output)["error"]


def test_status(fake):
    fake.replies += [jsonl(charge(1, day="2026-12-07T08:00:00Z"))]
    out = json.loads(run("status", "--team", "team_x").output)
    assert out["ok"] and out["charges_yesterday"] == 1 and fake.calls[0]["params"]["teamId"] == "team_x"
    assert fake.calls[0]["params"]["from"] == "2026-12-06T08:00:00Z"


def test_setup_declares_tzdata():
    """Codex #821: no system tz database (Windows) → ZoneInfo fails at import without tzdata."""
    from pathlib import Path

    setup = (Path(__file__).resolve().parents[3] / "setup.py").read_text()
    assert '"tzdata"' in setup
