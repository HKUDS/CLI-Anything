"""Unit tests with a fake HTTP session. No network, no key."""

import json
from datetime import datetime, timezone

import pytest
from click.testing import CliRunner

from cli_anything.openai_billing import openai_billing_cli as cli_mod
from cli_anything.openai_billing.core.client import OpenAIClient, cost_results, to_rows
from cli_anything.openai_billing.core.spendmodel import SpendError

KEY = "sk-admin-SECRET123"


class FakeResp:
    def __init__(self, status, body):
        self.status_code = status
        self._text = body if isinstance(body, str) else json.dumps(body)

    def json(self, **kw):
        return json.loads(self._text, **kw)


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


def result(value, cur="usd", line_item="gpt-6, input", project="proj_a"):
    return {"object": "organization.costs.result", "amount": {"value": value, "currency": cur},
            "line_item": line_item, "project_id": project}


def page(results, more=False, nxt=None):
    return FakeResp(200, {"object": "page", "data": [{"object": "bucket", "start_time": 1, "end_time": 2,
                                                      "results": results}],
                          "has_more": more, "next_page": nxt})


def client(*replies):
    s = FakeSession(*replies)
    return OpenAIClient(KEY, session=s), s


START = datetime(2026, 11, 1, tzinfo=timezone.utc)
END = datetime(2026, 12, 1, tzinfo=timezone.utc)


def test_pages_follow_next_page_with_same_params():
    c, s = client(page([result(1.5)], True, "pg_2"), page([result(0.25)]))
    rows = cost_results(c, START, END)
    assert len(rows) == 2
    assert s.calls[0]["params"]["group_by"] == ["project_id", "line_item"]
    assert s.calls[0]["params"]["bucket_width"] == "1d"
    assert "page" not in s.calls[0]["params"] and s.calls[1]["params"]["page"] == "pg_2"
    assert s.calls[1]["params"]["start_time"] == s.calls[0]["params"]["start_time"]
    assert s.calls[0]["headers"]["Authorization"] == f"Bearer {KEY}"


@pytest.mark.parametrize("reply", [
    {"data": [], "has_more": None},                      # has_more missing
    {"data": [], "has_more": True, "next_page": None},   # more, but no cursor
    {"has_more": False},                                 # no data
    {"data": [{"results": None}], "has_more": False},    # bucket without results
])
def test_broken_page_is_an_error(reply):
    c, _ = client(FakeResp(200, reply))
    with pytest.raises(SpendError):
        cost_results(c, START, END)


def test_amount_is_decimal_never_float():
    c, _ = client(page([result(0.1), result(0.2)]))
    rows = to_rows(cost_results(c, START, END))
    assert sum(r[1] for r in rows) == __import__("decimal").Decimal("0.3")
    assert rows[0][3] == "USD"  # lower case upper-cased


@pytest.mark.parametrize("bad", [
    {"line_item": "x", "project_id": "p"},                                  # no amount
    {"amount": {"value": None, "currency": "usd"}, "line_item": "x"},       # null value
    {"amount": {"value": 1, "currency": ""}, "line_item": "x"},             # no currency
    {"amount": {"value": "lots", "currency": "usd"}},                       # not a number
])
def test_result_without_usable_amount_is_an_error(bad):
    with pytest.raises(SpendError):
        to_rows([bad])


def test_null_line_item_and_project_kept_not_dropped():
    rows = to_rows([result(2, line_item=None, project=None)])
    assert rows == [("line_item:none", 2, None, "USD")]


def test_http_errors():
    c, _ = client(FakeResp(401, {"error": {"message": "bad key", "code": "invalid_api_key"}}))
    with pytest.raises(SpendError) as e:
        cost_results(c, START, END)
    assert "Admin key" in str(e.value) and e.value.code == "invalid_api_key" and not e.value.retryable
    c, _ = client(FakeResp(429, {"error": {"message": "slow down"}}))
    with pytest.raises(SpendError) as e:
        cost_results(c, START, END)
    assert e.value.retryable
    c, _ = client(FakeResp(502, "<html>bad gateway</html>"))
    with pytest.raises(SpendError) as e:
        cost_results(c, START, END)
    assert e.value.retryable


def test_network_error_never_shows_key():
    c, _ = client(OSError(f"connection reset, header Bearer {KEY}"))
    with pytest.raises(SpendError) as e:
        cost_results(c, START, END)
    assert KEY not in str(e.value) and e.value.retryable


# ── CLI ──────────────────────────────────────────────────────────────


@pytest.fixture
def fake(monkeypatch):
    sess = FakeSession()
    monkeypatch.setenv("OPENAI_ADMIN_KEY", KEY)
    monkeypatch.setattr(cli_mod, "_client_factory", lambda key: OpenAIClient(key, session=sess))
    monkeypatch.setattr(cli_mod, "_now", lambda: datetime(2026, 12, 8, tzinfo=timezone.utc))
    return sess


def run(*args):
    return CliRunner().invoke(cli_mod.cli, ["--json", *args])


def test_spend_month_closed(fake):
    fake.replies += [page([result(1.5, project="proj_a"), result(0.5, project="proj_a"),
                           result(3, line_item="dall-e", project=None)])]
    r = run("spend", "month", "--month", "2026-11")
    out = json.loads(r.output)
    assert r.exit_code == 0
    assert out == {"month": "2026-11", "currency": "USD", "complete": True, "estimate": False,
                   "total": "5.0",
                   "lines": [{"item": "line_item:dall-e", "amount": "3", "project": None},
                             {"item": "line_item:gpt-6, input", "amount": "2.0", "project": "proj_a"}]}
    p = fake.calls[0]["params"]
    assert p["start_time"] == int(START.timestamp()) and p["end_time"] == int(END.timestamp())


def test_spend_month_open_is_estimate(fake):
    fake.replies += [page([result(1)])]
    out = json.loads(run("spend", "month").output)
    assert out["month"] == "2026-12" and out["complete"] is False and out["estimate"] is True


def test_spend_month_future_refused(fake):
    r = run("spend", "month", "--month", "2027-02")
    assert r.exit_code == 1 and "not started" in json.loads(r.output)["error"] and not fake.calls


def test_two_currencies_refused(fake):
    fake.replies += [page([result(1), result(1, cur="eur")])]
    r = run("spend", "month", "--month", "2026-11")
    assert r.exit_code == 1 and "mixes currencies" in json.loads(r.output)["error"]


def test_partial_pages_never_give_a_total(fake):
    fake.replies += [page([result(1)], True, "pg_2"), FakeResp(500, {"error": {"message": "boom"}})]
    r = run("spend", "month", "--month", "2026-11")
    out = json.loads(r.output)
    assert r.exit_code == 1 and "total" not in out and out["retryable"] is True


def test_missing_key(monkeypatch):
    monkeypatch.delenv("OPENAI_ADMIN_KEY", raising=False)
    r = run("spend", "month")
    assert r.exit_code == 1 and "OPENAI_ADMIN_KEY" in json.loads(r.output)["error"]


def test_status(fake):
    fake.replies += [page([result(1)])]
    out = json.loads(run("status").output)
    assert out["ok"] is True and out["results_last_day"] == 1
    assert KEY not in json.dumps(out)
