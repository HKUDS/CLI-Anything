"""Unit tests for cli-anything-stripe. No network, no Stripe key needed."""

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
    idempotency_key,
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
                "currency": "usd", "ok": False})
    assert log.refunded_today("usd", "live") == 300
    rows = log.read()
    assert len(rows) == 3 and "ts" in rows[0]
    assert len(log.read(limit=1)) == 1


def test_idempotency_key_stable():
    a = idempotency_key("POST", "/v1/refunds", {"charge": "ch_1"}, "2026-12-03")
    assert a == idempotency_key("POST", "/v1/refunds", {"charge": "ch_1"}, "2026-12-03")
    assert a != idempotency_key("POST", "/v1/refunds", {"charge": "ch_2"}, "2026-12-03")
    assert a != idempotency_key("POST", "/v1/refunds", {"charge": "ch_1"}, "2026-12-04")
    assert a.startswith("cli-")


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
