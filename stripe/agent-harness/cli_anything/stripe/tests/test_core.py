"""Unit tests for cli-anything-stripe. No network, no Stripe key needed."""

from datetime import datetime, timezone

import pytest

from cli_anything.stripe.core.money import format_minor, to_minor


# ── money ────────────────────────────────────────────────────────────


def test_to_minor_two_decimal():
    assert to_minor("12.5", "usd") == 1250
    assert to_minor("0.01", "EUR") == 1


def test_to_minor_zero_decimal():
    assert to_minor("50000", "vnd") == 50000
    with pytest.raises(ValueError):
        to_minor("10.5", "jpy")


def test_to_minor_three_decimal():
    assert to_minor("1.5", "kwd") == 1500


def test_to_minor_rejects_extra_precision_and_negative():
    with pytest.raises(ValueError):
        to_minor("1.234", "usd")
    with pytest.raises(ValueError):
        to_minor("-1", "usd")
    with pytest.raises(ValueError):
        to_minor("abc", "usd")
    with pytest.raises(ValueError):
        to_minor("0", "usd")


def test_format_minor():
    assert format_minor(1250, "usd") == "12.50 USD"
    assert format_minor(50000, "vnd") == "50000 VND"
    assert format_minor(1500, "kwd") == "1.500 KWD"


# ── client ───────────────────────────────────────────────────────────

from cli_anything.stripe.core.client import (  # noqa: E402
    StripeClient,
    StripeError,
    encode_params,
    get_api_key,
)


class FakeResp:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        return self.responses.pop(0)


def test_encode_params_nested():
    got = encode_params(
        {"a": {"b": 1}, "items": [{"price": "p"}], "x": None, "t": True}
    )
    assert ("a[b]", "1") in got
    assert ("items[0][price]", "p") in got
    assert ("t", "true") in got
    assert all(k != "x" for k, _ in got)


def test_request_sends_auth_and_idempotency():
    s = FakeSession([FakeResp(200, {"id": "prod_1"})])
    c = StripeClient("sk_test_x", session=s)
    out = c.request("POST", "/v1/products", {"name": "A"}, idempotency_key="k1")
    assert out["id"] == "prod_1"
    method, url, kw = s.calls[0]
    assert method == "POST"
    assert url == "https://api.stripe.com/v1/products"
    assert kw["headers"]["Authorization"] == "Bearer sk_test_x"
    assert kw["headers"]["Idempotency-Key"] == "k1"
    assert ("name", "A") in kw["data"]


def test_get_uses_query_params():
    s = FakeSession([FakeResp(200, {"id": "x"})])
    StripeClient("sk_test_x", session=s).request("GET", "/v1/products/x", {"expand": ["a"]})
    assert s.calls[0][2]["params"] == [("expand[0]", "a")]
    assert "data" not in s.calls[0][2]


def test_request_maps_error():
    body = {"error": {"message": "No such charge", "code": "resource_missing",
                      "type": "invalid_request_error"}}
    s = FakeSession([FakeResp(404, body)])
    with pytest.raises(StripeError) as e:
        StripeClient("sk_test_x", session=s).request("GET", "/v1/charges/ch_1")
    assert e.value.status == 404
    assert e.value.code == "resource_missing"
    assert "No such charge" in str(e.value)


def test_list_all_pages():
    s = FakeSession([
        FakeResp(200, {"data": [{"id": "a"}], "has_more": True}),
        FakeResp(200, {"data": [{"id": "b"}], "has_more": False}),
    ])
    rows = StripeClient("sk_test_x", session=s).list_all("/v1/products")
    assert [r["id"] for r in rows] == ["a", "b"]
    assert ("starting_after", "a") in s.calls[1][2]["params"]


def test_list_all_respects_limit():
    s = FakeSession([FakeResp(200, {"data": [{"id": "a"}, {"id": "b"}], "has_more": True})])
    rows = StripeClient("sk_test_x", session=s).list_all("/v1/products", limit=2)
    assert len(rows) == 2 and len(s.calls) == 1


def test_get_api_key(monkeypatch):
    monkeypatch.delenv("STRIPE_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="STRIPE_API_KEY"):
        get_api_key()
    monkeypatch.setenv("STRIPE_API_KEY", " sk_test_1 ")
    assert get_api_key() == "sk_test_1"


# ── guard ────────────────────────────────────────────────────────────

from cli_anything.stripe.core.guard import (  # noqa: E402
    AuditLog,
    GuardConfig,
    GuardError,
    check_mode,
    check_refund,
    new_key,
    key_mode,
)


def test_key_mode():
    assert key_mode("sk_test_1") == "test"
    assert key_mode("rk_live_1") == "live"
    with pytest.raises(ValueError):
        key_mode("pk_test_1")


def test_check_mode_blocks_live_without_flag():
    with pytest.raises(GuardError, match="--live"):
        check_mode("sk_live_1", live_flag=False)
    assert check_mode("sk_live_1", live_flag=True) == "live"
    with pytest.raises(GuardError):
        check_mode("sk_test_1", live_flag=True)
    assert check_mode("sk_test_1", live_flag=False) == "test"


def test_check_refund_live_requires_cap():
    with pytest.raises(GuardError, match="config"):
        check_refund(GuardConfig({}, {}), "live", 100, "usd", 0)
    check_refund(GuardConfig({}, {}), "test", 100, "usd", 0)


def test_check_refund_caps():
    cfg = GuardConfig({"usd": 5000}, {"usd": 8000})
    check_refund(cfg, "live", 5000, "usd", 0)
    with pytest.raises(GuardError):
        check_refund(cfg, "live", 5001, "usd", 0)
    with pytest.raises(GuardError):
        check_refund(cfg, "live", 4000, "usd", 4001)
    # caps also apply in test mode once set
    with pytest.raises(GuardError):
        check_refund(cfg, "test", 5001, "usd", 0)


def test_guard_config_load(tmp_path):
    assert GuardConfig.load(tmp_path / "missing.json") == GuardConfig({}, {})
    p = tmp_path / "config.json"
    p.write_text('{"max_refund": {"USD": 5000}, "daily_refund_cap": {"usd": 9000}}')
    cfg = GuardConfig.load(p)
    assert cfg.max_refund == {"usd": 5000}
    assert cfg.daily_refund_cap == {"usd": 9000}


def test_audit_log_roundtrip_and_daily_sum(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    assert log.read() == []
    log.append({"action": "refund.create", "mode": "live", "amount": 300,
                "currency": "usd", "ok": True})
    log.append({"action": "refund.create", "mode": "test", "amount": 999,
                "currency": "usd", "ok": True})
    log.append({"action": "refund.create", "mode": "live", "amount": 50,
                "currency": "usd", "ok": False, "outcome": "failed"})
    assert log.refunded_today("usd", "live") == 300
    # No outcome recorded = not known to have failed: stays reserved.
    log.append({"action": "refund.create", "mode": "live", "amount": 70,
                "currency": "usd", "ok": False})
    assert log.refunded_today("usd", "live") == 370
    rows = log.read()
    assert len(rows) == 4 and "ts" in rows[0]
    assert len(log.read(limit=1)) == 1


def test_new_key_random():
    a, b = new_key(), new_key()
    assert a != b and a.startswith("cli-")


# ── reports ──────────────────────────────────────────────────────────

from cli_anything.stripe.core.reports import churn, monthly_amount, mrr  # noqa: E402


def _sub(status, amount, interval="month", count=1, qty=1, cur="usd", canceled_at=None):
    return {
        "status": status,
        "canceled_at": canceled_at,
        "items": {"data": [{
            "quantity": qty,
            "price": {"unit_amount": amount, "currency": cur,
                      "recurring": {"interval": interval, "interval_count": count}},
        }]},
    }


def test_monthly_amount():
    assert monthly_amount(12000, 1, "year", 1) == 1000
    assert monthly_amount(1000, 2, "month", 3) == pytest.approx(666.67, 0.01)
    assert monthly_amount(100, 1, "week", 1) == pytest.approx(433.33, 0.01)
    assert monthly_amount(10, 1, "day", 1) == pytest.approx(304.17, 0.01)


def test_mrr_filters_status_and_groups_currency():
    subs = [
        _sub("active", 1000),
        _sub("past_due", 500),
        _sub("trialing", 9999),
        _sub("canceled", 9999),
        _sub("active", 12000, "year", cur="eur"),
    ]
    assert mrr(subs) == {"usd": 1500, "eur": 1000}


def test_mrr_skips_items_without_recurring_price():
    s = _sub("active", 1000)
    s["items"]["data"].append({"quantity": 1, "price": {"unit_amount": 500, "currency": "usd", "recurring": None}})
    assert mrr([s]) == {"usd": 1000}


def test_churn():
    canceled = [
        _sub("canceled", 1000, canceled_at=200),
        _sub("canceled", 1000, canceled_at=50),
    ]
    r = churn(canceled, active_count=8, since_ts=100)
    assert r["canceled"] == 1
    assert r["active"] == 8
    assert r["rate"] == pytest.approx(1 / 9)
    assert r["lost_mrr"] == {"usd": 1000}


def test_churn_empty():
    assert churn([], active_count=0, since_ts=0)["rate"] == 0


# ── CLI (Click runner, fake Stripe client) ───────────────────────────

import json  # noqa: E402

from click.testing import CliRunner  # noqa: E402

from cli_anything.stripe import stripe_cli  # noqa: E402


class FakeClient:
    def __init__(self):
        self.responses = []
        self.calls = []

    def queue(self, *bodies):
        self.responses.extend(bodies)

    def request(self, method, path, params=None, idempotency_key=None):
        self.calls.append((method, path, params or {}, idempotency_key))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def list_all(self, path, params=None, limit=None):
        self.calls.append(("LIST", path, params or {}, None))
        return self.responses.pop(0)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLI_ANYTHING_STRIPE_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def fake(monkeypatch, home):
    client = FakeClient()
    monkeypatch.setenv("STRIPE_API_KEY", "sk_test_fake")
    monkeypatch.setattr(stripe_cli, "_client_factory", lambda key: client)
    return client


def run(*args):
    return CliRunner().invoke(stripe_cli.cli, ["--json", *args])


def test_missing_key_is_json_error(monkeypatch, home):
    monkeypatch.delenv("STRIPE_API_KEY", raising=False)
    r = run("product", "list")
    assert r.exit_code == 1
    assert "STRIPE_API_KEY" in json.loads(r.output)["error"]


def test_live_key_blocked(monkeypatch, fake):
    monkeypatch.setenv("STRIPE_API_KEY", "sk_live_x")
    r = run("product", "list")
    assert r.exit_code == 1 and "--live" in r.output
    assert fake.calls == []


def test_product_create_dry_run_sends_nothing(fake):
    r = run("product", "create", "--name", "Pro", "--dry-run")
    out = json.loads(r.output)
    assert out["dry_run"] is True
    assert out["params"]["name"] == "Pro"
    assert out["mode"] == "test"
    assert fake.calls == []


def test_dry_run_works_without_key(monkeypatch, home):
    monkeypatch.delenv("STRIPE_API_KEY", raising=False)
    r = run("product", "create", "--name", "Pro", "--dry-run")
    assert r.exit_code == 0 and json.loads(r.output)["mode"] is None


def test_product_create_sends_idempotency_and_audits(fake, home):
    fake.queue({"id": "prod_1", "name": "Pro"})
    r = run("product", "create", "--name", "Pro")
    assert json.loads(r.output)["id"] == "prod_1"
    method, path, params, key = fake.calls[0]
    assert (method, path, params) == ("POST", "/v1/products", {"name": "Pro"})
    assert key.startswith("cli-")
    entry = stripe_cli.AuditLog(home / "audit.jsonl").read()[-1]
    assert entry["action"] == "product.create" and entry["ok"] is True


def test_live_write_needs_yes(monkeypatch, fake):
    monkeypatch.setenv("STRIPE_API_KEY", "sk_live_x")
    r = CliRunner().invoke(stripe_cli.cli, ["--json", "--live", "product", "create", "--name", "Pro"])
    assert r.exit_code == 1 and "--yes" in r.output
    assert fake.calls == []


def test_price_create_converts_amount(fake):
    fake.queue({"id": "price_1", "unit_amount": 999, "currency": "usd"})
    r = run("price", "create", "--product", "prod_1", "--amount", "9.99",
            "--currency", "usd", "--interval", "month")
    assert r.exit_code == 0, r.output
    params = fake.calls[0][2]
    assert params["unit_amount"] == 999
    assert params["recurring"] == {"interval": "month", "interval_count": 1}


def test_price_create_bad_amount(fake):
    r = run("price", "create", "--product", "prod_1", "--amount", "9.999", "--currency", "usd")
    assert r.exit_code == 1 and "decimal" in json.loads(r.output)["error"]


def test_payment_link_create(fake):
    fake.queue({"id": "plink_1", "url": "https://buy.stripe.com/test_x"})
    r = run("payment-link", "create", "--price", "price_1", "--quantity", "2")
    assert json.loads(r.output)["url"].startswith("https://buy.stripe.com/")
    assert fake.calls[0][2] == {"line_items": [{"price": "price_1", "quantity": 2}]}


def test_refund_needs_yes(fake):
    fake.queue({"id": "pi_1", "amount": 1000, "amount_received": 1000, "currency": "usd"})
    r = run("refund", "create", "--payment-intent", "pi_1")
    assert r.exit_code == 1 and "--yes" in r.output
    assert [c[0] for c in fake.calls] == ["GET"]


def test_refund_dry_run_shows_amount(fake):
    fake.queue({"id": "pi_1", "amount": 1000, "amount_received": 1000, "currency": "usd"})
    r = run("refund", "create", "--payment-intent", "pi_1", "--amount", "2.50", "--dry-run")
    out = json.loads(r.output)
    assert out["amount_display"] == "2.50 USD"
    assert out["params"] == {"payment_intent": "pi_1", "amount": 250}


def test_refund_with_yes_writes_audit(fake, home):
    fake.queue(
        {"id": "pi_1", "amount": 1000, "amount_received": 1000, "currency": "usd"},
        {"id": "re_1", "amount": 1000, "currency": "usd", "status": "succeeded"},
    )
    r = run("refund", "create", "--payment-intent", "pi_1", "--yes")
    assert json.loads(r.output)["id"] == "re_1"
    entry = stripe_cli.AuditLog(home / "audit.jsonl").read()[-1]
    assert entry["action"] == "refund.create"
    assert entry["amount"] == 1000 and entry["currency"] == "usd"


def test_refund_over_cap_blocked(fake, home):
    (home / "config.json").write_text('{"max_refund": {"usd": 500}, "daily_refund_cap": {"usd": 900}}')
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 0, "currency": "usd"})
    r = run("refund", "create", "--charge", "ch_1", "--yes")
    assert r.exit_code == 1 and "max_refund" in r.output
    assert len(fake.calls) == 1


def test_refund_requires_exactly_one_source(fake):
    r = run("refund", "create", "--yes")
    assert r.exit_code == 1


def test_subscription_cancel_at_period_end(fake):
    fake.queue({"id": "sub_1", "cancel_at_period_end": True})
    r = run("subscription", "cancel", "sub_1", "--at-period-end", "--yes")
    assert r.exit_code == 0
    assert fake.calls[0][:3] == ("POST", "/v1/subscriptions/sub_1", {"cancel_at_period_end": True})


def test_subscription_cancel_now_uses_delete_without_idem_key(fake):
    fake.queue({"id": "sub_1", "status": "canceled"})
    run("subscription", "cancel", "sub_1", "--yes")
    method, path, _, key = fake.calls[0]
    assert (method, path, key) == ("DELETE", "/v1/subscriptions/sub_1", None)


def test_timed_out_delete_can_be_resolved(fake, home):
    fake.queue(StripeError("timed out", status=0))
    r = run("subscription", "cancel", "sub_1", "--yes")
    assert r.exit_code == 1
    rows = stripe_cli.AuditLog(home / "audit.jsonl").read()
    assert rows[-1]["outcome"] == "unknown" and rows[-1]["idempotency_key"] is None
    k = rows[-1]["audit_key"]
    assert k and rows[-1]["request_id"]
    out = json.loads(run("audit", "resolve", "--key", k, "--outcome", "ok", "--id", "sub_1").output)
    assert out["ok"] is True and out["audit_key"] == k


def test_product_list(fake):
    fake.queue([{"id": "prod_1", "name": "A", "active": True}])
    out = json.loads(run("product", "list", "--limit", "5").output)
    assert out["count"] == 1 and out["data"][0]["id"] == "prod_1"
    assert fake.calls[0][:2] == ("LIST", "/v1/products")


def test_report_mrr(fake):
    fake.queue([_sub("active", 1000), _sub("trialing", 5000)])
    out = json.loads(run("report", "mrr").output)
    assert out["mrr"] == {"usd": 1000}
    assert out["display"] == {"usd": "10.00 USD"}
    assert out["subscriptions_counted"] == 1


def test_report_churn(fake):
    import time
    now = int(time.time())
    fake.queue(
        [_sub("canceled", 1000, canceled_at=now - 100), _sub("canceled", 1000, canceled_at=now - 90 * 86400)],
        [_sub("active", 1000)] * 3,
    )
    out = json.loads(run("report", "churn", "--days", "30").output)
    assert out["canceled"] == 1 and out["active"] == 3
    assert out["rate"] == pytest.approx(0.25)


def test_status(fake):
    fake.queue({"available": [{"amount": 1234, "currency": "usd"}], "pending": []})
    out = json.loads(run("status").output)
    assert out["mode"] == "test"
    assert out["available"] == {"usd": "12.34 USD"}


def test_audit_list(fake, home):
    stripe_cli.AuditLog(home / "audit.jsonl").append({"action": "x", "ok": True})
    out = json.loads(run("audit", "list").output)
    assert out["count"] == 1


def test_network_error_becomes_stripe_error():
    import requests

    class Boom:
        def request(self, *a, **kw):
            raise requests.ConnectionError("dns fail")

    with pytest.raises(StripeError) as e:
        StripeClient("sk_test_x", session=Boom()).request("GET", "/v1/balance")
    assert e.value.status == 0 and "dns fail" in str(e.value)


def test_refund_custom_idempotency_key(fake):
    fake.queue(
        {"id": "pi_1", "amount": 1000, "amount_received": 1000, "currency": "usd"},
        {"id": "re_2", "amount": 250, "currency": "usd", "status": "succeeded"},
    )
    r = run("refund", "create", "--payment-intent", "pi_1", "--amount", "2.50",
            "--idempotency-key", "second-partial", "--yes")
    assert r.exit_code == 0, r.output
    assert fake.calls[1][3] == "second-partial"


# ── codex review fixes ───────────────────────────────────────────────


def test_isk_ugx_whole_units_times_100():
    # docs.stripe.com/currencies "Special cases": 5 UGX -> amount 500, no fractions.
    assert to_minor("5", "ugx") == 500
    assert to_minor("5", "ISK") == 500
    assert format_minor(500, "ugx") == "5 UGX"
    for cur in ("isk", "ugx"):
        with pytest.raises(ValueError, match="whole units"):
            to_minor("5.01", cur)
    assert to_minor("500", "jpy") == 500


def test_spend_lock_is_exclusive(tmp_path):
    fcntl = pytest.importorskip("fcntl")
    from cli_anything.stripe.core.guard import spend_lock

    lock = tmp_path / "spend.lock"
    with spend_lock(lock):
        with open(lock, "a+") as other:
            with pytest.raises(BlockingIOError):
                fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    with open(lock, "a+") as other:
        fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)  # free again


def test_refund_cap_check_and_post_inside_lock(fake, home, monkeypatch):
    import contextlib

    events = []

    @contextlib.contextmanager
    def tracking_lock(path):
        events.append("lock")
        yield
        events.append("unlock")

    monkeypatch.setattr(stripe_cli, "spend_lock", tracking_lock)
    real_read = stripe_cli.AuditLog.refunded_today
    monkeypatch.setattr(stripe_cli.AuditLog, "refunded_today",
                        lambda self, c, m, **k: events.append("cap") or real_read(self, c, m, **k))
    fake.queue(
        {"id": "pi_1", "amount": 1000, "amount_received": 1000, "currency": "usd"},
        {"id": "re_1", "amount": 1000, "currency": "usd", "status": "succeeded"},
    )
    real_request = fake.request
    fake.request = lambda *a, **k: events.append(a[0]) or real_request(*a, **k)
    r = run("refund", "create", "--payment-intent", "pi_1", "--yes")
    assert r.exit_code == 0, r.output
    assert events == ["GET", "lock", "cap", "POST", "unlock"]


# ── codex review round 2 ─────────────────────────────────────────────

from cli_anything.stripe.core.client import StripeError  # noqa: E402
from cli_anything.stripe.core.reports import skipped_items  # noqa: E402


def test_mrr_uses_unit_amount_decimal():
    s = _sub("active", None)
    s["items"]["data"][0]["price"]["unit_amount_decimal"] = "1000.4"
    assert mrr([s]) == {"usd": 1000}


def test_mrr_skips_metered_and_tiered_and_counts_them():
    s = _sub("active", 1000)
    s["items"]["data"].append({"price": {"unit_amount": 5, "currency": "usd",
                                         "recurring": {"interval": "month", "usage_type": "metered"}}})
    s["items"]["data"].append({"quantity": 1, "price": {"unit_amount": None, "currency": "usd",
                                                        "billing_scheme": "tiered",
                                                        "recurring": {"interval": "month"}}})
    assert mrr([s]) == {"usd": 1000}
    assert skipped_items([s, _sub("canceled", 1)]) == {"metered": 1, "no_unit_amount": 1}


def test_refunded_today_dedups_replayed_refund_id(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    for _ in range(2):  # idempotent replay returns the same refund
        log.append({"action": "refund.create", "mode": "live", "amount": 300, "currency": "usd",
                    "ok": True, "id": "re_1", "idempotency_key": "k1"})
    assert log.refunded_today("usd", "live") == 300


def test_refunded_today_counts_unknown_until_settled(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    base = {"action": "refund.create", "mode": "live", "currency": "usd"}
    log.append({**base, "amount": 400, "ok": False, "outcome": "unknown", "idempotency_key": "k1"})
    log.append({**base, "amount": 50, "ok": False, "outcome": "failed", "idempotency_key": "k2"})
    assert log.refunded_today("usd", "live") == 400          # timeout reserved, 4xx not
    log.append({**base, "amount": 400, "ok": True, "id": "re_9", "idempotency_key": "k1"})
    assert log.refunded_today("usd", "live") == 400          # retry confirmed it, counted once


def test_refund_network_error_audited_as_unknown(fake, home):
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 0, "currency": "usd"},
               StripeError("timed out", status=0))
    r = run("refund", "create", "--charge", "ch_1", "--yes")
    assert r.exit_code == 1
    e = stripe_cli.AuditLog(home / "audit.jsonl").read()[-1]
    assert e["outcome"] == "unknown" and e["idempotency_key"].startswith("cli-")
    assert stripe_cli.AuditLog(home / "audit.jsonl").refunded_today("usd", "test") == 1000


def test_refund_4xx_audited_as_failed(fake, home):
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 0, "currency": "usd"},
               StripeError("charge_already_refunded", status=400))
    run("refund", "create", "--charge", "ch_1", "--yes")
    e = stripe_cli.AuditLog(home / "audit.jsonl").read()[-1]
    assert e["outcome"] == "failed"
    assert stripe_cli.AuditLog(home / "audit.jsonl").refunded_today("usd", "test") == 0


def test_refund_payment_intent_uses_charge_balance(fake, home):
    fake.queue({"id": "pi_1", "amount": 1000, "amount_received": 1000, "currency": "usd",
                "latest_charge": {"id": "ch_1", "amount": 1000, "amount_refunded": 600}})
    r = run("refund", "create", "--payment-intent", "pi_1", "--dry-run")
    out = json.loads(r.output)
    assert out["amount"] == 400 and out["amount_display"] == "4.00 USD"
    assert fake.calls[0][2] == {"expand": ["latest_charge"]}


def test_refunded_today_full_refund_replay_keeps_reserved_amount(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    base = {"action": "refund.create", "mode": "live", "currency": "usd", "idempotency_key": "k1"}
    log.append({**base, "amount": 700, "ok": False, "outcome": "unknown"})
    # Retry: source now shows 0 refundable, replay logged with amount 0.
    log.append({**base, "amount": 0, "ok": True, "id": "re_1"})
    assert log.refunded_today("usd", "live") == 700


def test_refunded_today_pending_and_unknown_same_key_count_once(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    base = {"action": "refund.create", "mode": "live", "currency": "usd", "idempotency_key": "k1"}
    log.append({**base, "amount": 500, "ok": False, "outcome": "pending"})
    log.append({**base, "amount": 500, "ok": False, "outcome": "unknown"})
    assert log.refunded_today("usd", "live") == 500
    log.append({**base, "amount": 500, "ok": False, "outcome": "pending"})
    log.append({**base, "amount": 500, "ok": False, "outcome": "failed"})
    assert log.refunded_today("usd", "live") == 0


def test_refund_logs_stripe_returned_amount(fake, home):
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 1000, "currency": "usd"},
               {"id": "re_1", "amount": 1000, "currency": "usd"})
    run("refund", "create", "--charge", "ch_1", "--yes")
    rows = stripe_cli.AuditLog(home / "audit.jsonl").read()
    assert [r["outcome"] if not r["ok"] else "ok" for r in rows] == ["pending", "ok"]
    assert rows[-1]["amount"] == 1000


def test_refund_not_sent_when_audit_unwritable(fake, home, monkeypatch):
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 0, "currency": "usd"})

    def boom(self, entry):
        raise OSError("disk full")

    monkeypatch.setattr(stripe_cli.AuditLog, "append", boom)
    r = run("refund", "create", "--charge", "ch_1", "--yes")
    assert r.exit_code != 0
    assert [c[0] for c in fake.calls] == ["GET"]  # no POST


def test_retry_after_midnight_reuses_unsettled_key(fake, home):
    log = stripe_cli.AuditLog(home / "audit.jsonl")
    params = {"charge": "ch_1", "amount": 300}
    log.append({"action": "refund.create", "mode": "test", "currency": "usd", "amount": 300,
                "idempotency_key": "cli-yesterday", "ok": False, "outcome": "unknown",
                "request_id": stripe_cli.request_id("POST", "/v1/refunds", params)})
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 0, "currency": "usd"},
               {"id": "re_1", "amount": 300, "currency": "usd"})
    run("refund", "create", "--charge", "ch_1", "--amount", "3.00", "--yes")
    assert fake.calls[-1][3] == "cli-yesterday"



def _open_refund(home, ts, key="cli-old", amount=300):
    params = {"charge": "ch_1", "amount": amount}
    stripe_cli.AuditLog(home / "audit.jsonl").append({
        "action": "refund.create", "mode": "test", "currency": "usd", "amount": amount,
        "idempotency_key": key, "ok": False, "outcome": "unknown",
        "request_id": stripe_cli.request_id("POST", "/v1/refunds", params)})
    audit = home / "audit.jsonl"
    rows = [json.loads(x) for x in audit.read_text().splitlines()]
    rows[-1]["ts"] = ts
    audit.write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_stale_open_refund_blocks_retry(fake, home):
    _open_refund(home, "2000-01-01T00:00:00+00:00")
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 0, "currency": "usd"})
    r = run("refund", "create", "--charge", "ch_1", "--amount", "3.00", "--yes")
    assert r.exit_code == 1 and "audit resolve --key cli-old" in r.output
    assert [c[0] for c in fake.calls] == ["GET"]


def test_non_refund_write_decides_and_sends_under_lock(fake, home, monkeypatch):
    import contextlib

    events = []

    @contextlib.contextmanager
    def tracking_lock(path):
        events.append("lock")
        yield
        events.append("unlock")

    monkeypatch.setattr(stripe_cli, "spend_lock", tracking_lock)
    real_decide = stripe_cli._decide
    monkeypatch.setattr(stripe_cli, "_decide", lambda *a, **k: events.append("decide") or real_decide(*a, **k))
    real_append = stripe_cli.AuditLog.append
    monkeypatch.setattr(stripe_cli.AuditLog, "append",
                        lambda self, e: events.append("audit") or real_append(self, e))
    fake.queue({"id": "prod_1"})
    assert run("product", "create", "--name", "Pro").exit_code == 0
    assert events == ["lock", "decide", "audit", "audit", "unlock"]


def test_stale_open_product_create_refused(fake, home):
    params = {"name": "Pro"}
    stripe_cli.AuditLog(home / "audit.jsonl").append({
        "ts": "2000-01-01T00:00:00+00:00", "action": "product.create", "mode": "test",
        "method": "POST", "idempotency_key": "cli-old", "audit_key": "cli-old", "ok": False,
        "outcome": "unknown", "request_id": stripe_cli.request_id("POST", "/v1/products", params)})
    r = run("product", "create", "--name", "Pro", "--yes")
    assert r.exit_code == 1 and "audit resolve --key cli-old" in r.output
    assert fake.calls == []


def test_audit_resolve_unblocks_stale_refund(fake, home):
    _open_refund(home, "2000-01-01T00:00:00+00:00")
    r = run("audit", "resolve", "--key", "cli-old", "--outcome", "failed")
    assert r.exit_code == 0, r.output
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 0, "currency": "usd"},
               {"id": "re_2", "amount": 300, "currency": "usd"})
    r = run("refund", "create", "--charge", "ch_1", "--amount", "3.00", "--yes")
    assert r.exit_code == 0, r.output
    assert fake.calls[-1][3] != "cli-old"


def test_same_key_retry_not_counted_twice_against_cap(fake, home):
    from datetime import datetime, timezone
    (home / "config.json").write_text(json.dumps({"daily_refund_cap": {"usd": 300}}))
    _open_refund(home, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 0, "currency": "usd"},
               {"id": "re_1", "amount": 300, "currency": "usd"})
    r = run("refund", "create", "--charge", "ch_1", "--amount", "3.00", "--yes")
    assert r.exit_code == 0, r.output
    assert fake.calls[-1][3] == "cli-old"


def test_delete_write_logged_pending_first(fake, home, monkeypatch):
    def boom(self, entry):
        raise OSError("disk full")

    monkeypatch.setattr(stripe_cli.AuditLog, "append", boom)
    fake.queue({"id": "sub_1", "status": "canceled"})
    r = run("subscription", "cancel", "sub_1", "--yes")
    assert r.exit_code != 0 and fake.calls == []


def test_new_command_after_success_gets_new_key(fake, home):
    for rid in ("re_1", "re_2"):
        fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 0, "currency": "usd"},
                   {"id": rid, "amount": 300, "currency": "usd"})
        assert run("refund", "create", "--charge", "ch_1", "--amount", "3.00", "--yes").exit_code == 0
    assert fake.calls[1][3] != fake.calls[3][3]


def test_explicit_key_used_for_other_request_refused(fake, home):
    stripe_cli.AuditLog(home / "audit.jsonl").append({
        "action": "refund.create", "mode": "test", "currency": "usd", "amount": 300,
        "idempotency_key": "K", "request_id": "other", "ok": False, "outcome": "unknown"})
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 0, "currency": "usd"})
    r = run("refund", "create", "--charge", "ch_1", "--amount", "2.00", "--idempotency-key", "K", "--yes")
    assert r.exit_code == 1 and "different request" in r.output
    assert [c[0] for c in fake.calls] == ["GET"]


def test_explicit_stale_key_refused(fake, home):
    _open_refund(home, "2000-01-01T00:00:00+00:00")
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 0, "currency": "usd"})
    r = run("refund", "create", "--charge", "ch_1", "--amount", "3.00",
            "--idempotency-key", "cli-old", "--yes")
    assert r.exit_code == 1 and "audit resolve" in r.output


def test_explicit_key_of_old_success_refused(fake, home):
    params = {"charge": "ch_1", "amount": 300}
    stripe_cli.AuditLog(home / "audit.jsonl").append({
        "ts": "2000-01-01T00:00:00+00:00", "action": "refund.create", "mode": "test",
        "currency": "usd", "amount": 300, "idempotency_key": "K", "ok": True, "id": "re_1",
        "request_id": stripe_cli.request_id("POST", "/v1/refunds", params)})
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 300, "currency": "usd"})
    r = run("refund", "create", "--charge", "ch_1", "--amount", "3.00", "--idempotency-key", "K", "--yes")
    assert r.exit_code == 1 and "already succeeded" in r.output and "re_1" in r.output
    assert not [c for c in fake.calls if c[0] == "POST"]


def test_new_explicit_key_refused_while_attempt_open(fake, home):
    _open_refund(home, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 0, "currency": "usd"})
    r = run("refund", "create", "--charge", "ch_1", "--amount", "3.00",
            "--idempotency-key", "cli-fresh", "--yes")
    assert r.exit_code == 1 and "cli-old" in r.output and "no known outcome" in r.output
    assert not [c for c in fake.calls if c[0] == "POST"]


def test_refund_with_other_amount_refused_while_same_charge_unresolved(fake, home):
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 0, "currency": "usd"},
               StripeError("timed out", status=0))
    assert run("refund", "create", "--charge", "ch_1", "--amount", "3.00", "--yes").exit_code == 1
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 0, "currency": "usd"})
    r = run("refund", "create", "--charge", "ch_1", "--amount", "4.00", "--reason", "duplicate", "--yes")
    assert r.exit_code == 1 and "charge:ch_1" in r.output and "audit resolve" in r.output
    assert len([c for c in fake.calls if c[0] == "POST"]) == 1


def test_legacy_open_refund_blocks_refunds_until_resolved(fake, home):
    # Row from before request_id: timed-out refund, no charge recorded.
    import datetime as dt
    ts = dt.datetime.now(dt.timezone.utc).isoformat()
    (home / "audit.jsonl").write_text(json.dumps(
        {"ts": ts, "action": "refund.create", "mode": "test", "method": "POST",
         "path": "/v1/refunds", "amount": 300, "currency": "usd", "ok": False,
         "error": "timed out"}) + "\n")
    fake.queue({"id": "ch_9", "amount": 1000, "amount_refunded": 0, "currency": "usd"})
    r = run("refund", "create", "--charge", "ch_9", "--amount", "1.00", "--yes")
    assert r.exit_code == 1 and "before request ids" in r.output
    assert not [c for c in fake.calls if c[0] == "POST"]
    assert run("audit", "resolve", "--key", "row-0", "--outcome", "failed").exit_code == 0
    fake.queue({"id": "ch_9", "amount": 1000, "amount_refunded": 0, "currency": "usd"},
               {"id": "re_1", "amount": 100})
    assert run("refund", "create", "--charge", "ch_9", "--amount", "1.00", "--yes").exit_code == 0


def test_audit_resolve_runs_under_spend_lock(fake, home, monkeypatch):
    import contextlib
    events = []

    @contextlib.contextmanager
    def tracking(path):
        events.append("lock")
        yield
        events.append("unlock")

    fake.queue(StripeError("timed out", status=0))
    run("product", "create", "--name", "Pro", "--yes")
    key = stripe_cli.AuditLog(home / "audit.jsonl").read()[-1]["audit_key"]
    monkeypatch.setattr(stripe_cli, "spend_lock", tracking)
    real = stripe_cli.AuditLog.append
    monkeypatch.setattr(stripe_cli.AuditLog, "append",
                        lambda self, row: events.append("append") or real(self, row))
    assert run("audit", "resolve", "--key", key, "--outcome", "failed").exit_code == 0
    assert events == ["lock", "append", "unlock"]


def test_refund_row_without_scope_blocks_other_refunds(fake, home):
    # Written after request_id but before scope existed: charge unknown.
    import datetime as dt
    ts = dt.datetime.now(dt.timezone.utc).isoformat()
    (home / "audit.jsonl").write_text(json.dumps(
        {"ts": ts, "action": "refund.create", "mode": "test", "method": "POST",
         "path": "/v1/refunds", "request_id": "abc", "audit_key": "K1", "idempotency_key": "K1",
         "amount": 300, "currency": "usd", "ok": False, "outcome": "unknown"}) + "\n")
    fake.queue({"id": "ch_9", "amount": 1000, "amount_refunded": 0, "currency": "usd"})
    r = run("refund", "create", "--charge", "ch_9", "--amount", "1.00", "--yes")
    assert r.exit_code == 1 and "K1" in r.output
    assert not [c for c in fake.calls if c[0] == "POST"]


def test_refund_headroom_uses_captured_amount(fake, home):
    (home / "config.json").write_text(json.dumps({"max_refund": {"usd": 600}}))
    # Authorized 1000, captured 600: a full refund is 6.00, inside max_refund.
    fake.queue({"id": "ch_1", "amount": 1000, "amount_captured": 600, "amount_refunded": 0,
                "currency": "usd"}, {"id": "re_1", "amount": 600})
    r = run("refund", "create", "--charge", "ch_1", "--yes")
    assert r.exit_code == 0, r.output
    assert stripe_cli.AuditLog(home / "audit.jsonl").read()[-1]["amount"] == 600


def test_failed_row_for_other_request_keeps_reservation(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    base = {"action": "refund.create", "mode": "live", "currency": "usd", "idempotency_key": "K"}
    log.append({**base, "request_id": "r1", "amount": 500, "ok": False, "outcome": "unknown"})
    log.append({**base, "request_id": "r2", "amount": 200, "ok": False, "outcome": "failed"})
    assert log.refunded_today("usd", "live") == 500


def test_explicit_key_replay_of_success_not_counted_twice(fake, home):
    (home / "config.json").write_text(json.dumps({"daily_refund_cap": {"usd": 300}}))
    params = {"charge": "ch_1", "amount": 300}
    stripe_cli.AuditLog(home / "audit.jsonl").append({
        "action": "refund.create", "mode": "test", "currency": "usd", "amount": 300,
        "idempotency_key": "K", "ok": True, "id": "re_1",
        "request_id": stripe_cli.request_id("POST", "/v1/refunds", params)})
    fake.queue({"id": "ch_1", "amount": 1000, "amount_refunded": 300, "currency": "usd"},
               {"id": "re_1", "amount": 300, "currency": "usd"})
    r = run("refund", "create", "--charge", "ch_1", "--amount", "3.00", "--idempotency-key", "K", "--yes")
    assert r.exit_code == 0, r.output
    assert stripe_cli.AuditLog(home / "audit.jsonl").refunded_today("usd", "test") == 300


def test_2xx_without_json_is_unknown_not_ok(fake, home):
    from cli_anything.stripe.core.client import StripeError as SE
    fake.queue(SE("Stripe returned HTTP 200 without a JSON body", status=200, code="bad_response"))
    assert run("product", "create", "--name", "Pro", "--yes").exit_code == 1
    rows = stripe_cli.AuditLog(home / "audit.jsonl").read()
    assert [r["outcome"] for r in rows] == ["pending", "unknown"]


def test_reply_without_id_is_unknown(fake, home):
    fake.queue({})
    assert run("product", "create", "--name", "Pro", "--yes").exit_code == 1
    assert stripe_cli.AuditLog(home / "audit.jsonl").read()[-1]["outcome"] == "unknown"
