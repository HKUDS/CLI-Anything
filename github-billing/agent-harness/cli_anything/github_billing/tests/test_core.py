"""Unit tests with a fake HTTP session. No network, no token."""

import json
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from click.testing import CliRunner

from cli_anything.github_billing import github_billing_cli as cli_mod
from cli_anything.github_billing.core.client import (API_VERSION, GitHubClient, to_rows, usage_items,
                                                     usage_path)
from cli_anything.github_billing.core.spendmodel import SpendError

TOKEN = "ghp_SECRET123"


class FakeResp:
    def __init__(self, status, body, headers=None):
        self.status_code = status
        self._text = body if isinstance(body, str) else json.dumps(body)
        self.headers = headers or {}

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


def item(net, product="actions", sku="actions_linux", repo="me/app", day="2026-11-03T00:00:00Z"):
    d = {"date": day, "product": product, "sku": sku, "quantity": 10, "unitType": "minutes",
         "pricePerUnit": 0.008, "grossAmount": net + 1, "discountAmount": 1, "netAmount": net}
    if repo is not None:
        d["repositoryName"] = repo
    return d


def usage(*items):
    return FakeResp(200, {"usageItems": list(items)})


def test_usage_path():
    assert usage_path("acme", None) == "/organizations/acme/settings/billing/usage"
    assert usage_path(None, "me") == "/users/me/settings/billing/usage"
    for org, user in [(None, None), ("a", "b"), ("../x", None), (None, "a/b"), ("a b", None)]:
        with pytest.raises(ValueError):
            usage_path(org, user)


def test_request_shape():
    s = FakeSession(usage())
    usage_items(GitHubClient(TOKEN, session=s), "/users/me/settings/billing/usage", "2026-11")
    c = s.calls[0]
    assert c["url"] == "https://api.github.com/users/me/settings/billing/usage"
    assert c["params"] == {"year": 2026, "month": 11}
    assert c["headers"]["X-GitHub-Api-Version"] == API_VERSION
    assert c["headers"]["Authorization"] == f"Bearer {TOKEN}"


def test_rows_use_net_amount_and_repo():
    rows = to_rows(json.loads(json.dumps([item(1.5), item(0.25, repo=None)]), parse_float=Decimal), "2026-11")
    assert rows == [("sku:actions/actions_linux", Decimal("1.5"), "me/app", "USD"),
                    ("sku:actions/actions_linux", Decimal("0.25"), None, "USD")]


@pytest.mark.parametrize("bad", [
    {k: v for k, v in item(1).items() if k != "netAmount"},
    {**item(1), "netAmount": None},
    {**item(1), "sku": ""},
    {**item(1), "date": "2026-10-31T00:00:00Z"},   # outside the month asked
    "not an object",
])
def test_bad_item_is_an_error(bad):
    with pytest.raises(SpendError):
        to_rows([bad], "2026-11")


def test_no_usage_items_is_an_error():
    s = FakeSession(FakeResp(200, {"items": []}))
    with pytest.raises(SpendError):
        usage_items(GitHubClient(TOKEN, session=s), "/users/me/settings/billing/usage", "2026-11")


@pytest.mark.parametrize("status,retryable,hint", [(404, False, True), (403, False, True),
                                                   (429, True, False), (503, True, False)])
def test_http_errors(status, retryable, hint):
    s = FakeSession(FakeResp(status, {"message": "nope"}))
    with pytest.raises(SpendError) as e:
        usage_items(GitHubClient(TOKEN, session=s), "/users/me/settings/billing/usage", "2026-11")
    assert e.value.retryable is retryable
    assert ("enhanced billing" in str(e.value)) is hint


def test_network_error_never_shows_token():
    s = FakeSession(OSError(f"reset {TOKEN}"))
    with pytest.raises(SpendError) as e:
        usage_items(GitHubClient(TOKEN, session=s), "/users/me/settings/billing/usage", "2026-11")
    assert TOKEN not in str(e.value) and e.value.retryable


# ── CLI ──────────────────────────────────────────────────────────────


@pytest.fixture
def fake(monkeypatch):
    sess = FakeSession()
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    monkeypatch.setattr(cli_mod, "_client_factory", lambda tok: GitHubClient(tok, session=sess))
    monkeypatch.setattr(cli_mod, "_now", lambda: datetime(2026, 12, 8, tzinfo=timezone.utc))
    return sess


def run(*args):
    return CliRunner().invoke(cli_mod.cli, ["--json", *args])


def test_spend_month_org(fake):
    fake.replies += [usage(item(1.5), item(0.5), item(4, product="copilot", sku="copilot_business", repo=None))]
    r = run("spend", "month", "--org", "acme", "--month", "2026-11")
    assert r.exit_code == 0, r.output
    out = json.loads(r.output)
    assert out == {"month": "2026-11", "currency": "USD", "complete": True, "estimate": False,
                   "total": "6.0", "account": "acme",
                   "lines": [{"item": "sku:actions/actions_linux", "amount": "2.0", "project": "me/app"},
                             {"item": "sku:copilot/copilot_business", "amount": "4", "project": None}]}
    assert "/organizations/acme/" in fake.calls[0]["url"]


def test_spend_month_open_is_estimate(fake):
    fake.replies += [usage(item(1, day="2026-12-02"))]
    out = json.loads(run("spend", "month", "--user", "me").output)
    assert out["month"] == "2026-12" and out["complete"] is False


def test_needs_exactly_one_account(fake):
    for args in [[], ["--org", "a", "--user", "b"]]:
        r = run("spend", "month", *args)
        assert r.exit_code == 1 and "exactly one" in json.loads(r.output)["error"]
    assert not fake.calls


def test_future_month_refused(fake):
    r = run("spend", "month", "--user", "me", "--month", "2027-01")
    assert r.exit_code == 1 and not fake.calls


def test_missing_token(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    r = run("spend", "month", "--user", "me")
    assert r.exit_code == 1 and "GITHUB_TOKEN" in json.loads(r.output)["error"]


def test_status(fake):
    fake.replies += [usage(item(1, day="2026-12-01"))]
    out = json.loads(run("status", "--user", "me").output)
    assert out["ok"] and out["kind"] == "user" and out["items_this_month"] == 1
    assert TOKEN not in json.dumps(out)


@pytest.mark.parametrize("status,headers,body", [
    (403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1765000000"}, {"message": "API rate limit exceeded"}),
    (403, {"retry-after": "60"}, {"message": "You have exceeded a secondary rate limit"}),
    (403, {}, {"message": "You have exceeded a secondary rate limit"}),
    (429, {"retry-after": "5"}, {"message": "slow down"}),
])
def test_rate_limited_is_retryable_without_billing_hint(status, headers, body):
    """Codex #820: a throttled 403 is not an account problem."""
    from cli_anything.github_billing.core.client import GitHubClient

    c = GitHubClient("tok", session=FakeSession(FakeResp(status, body, headers)))
    with pytest.raises(SpendError) as e:
        c.get("/users/me/settings/billing/usage", {})
    assert e.value.retryable and e.value.code == "rate_limited" and "enhanced billing" not in str(e.value)
