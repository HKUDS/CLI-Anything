"""Unit tests for cli-anything-porkbun. No network, no keys needed."""

import pytest

from cli_anything.porkbun.core.client import PorkbunClient, PorkbunError, get_keys
from cli_anything.porkbun.core.money import fmt_cents, to_cents


# ── money ────────────────────────────────────────────────────────────


def test_to_cents():
    assert to_cents("9.73") == 973
    assert to_cents("10") == 1000
    assert to_cents(" 0.5 ") == 50
    for bad in ("1.234", "0", "-1", "x", ""):
        with pytest.raises(ValueError):
            to_cents(bad)


def test_fmt_cents():
    assert fmt_cents(973) == "9.73 USD"
    assert fmt_cents(100000) == "1000.00 USD"


# ── client ───────────────────────────────────────────────────────────


class FakeResp:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_call_adds_keys_and_idem():
    s = FakeSession([FakeResp(200, {"status": "SUCCESS"})])
    PorkbunClient("pk1_sb_a", "sk1_sb_b", session=s).call("/ping", {"x": 1}, idempotency_key="k")
    url, kw = s.calls[0]
    assert url == "https://api.porkbun.com/api/json/v3/ping"
    assert kw["json"] == {"x": 1, "apikey": "pk1_sb_a", "secretapikey": "sk1_sb_b"}
    assert kw["headers"]["Idempotency-Key"] == "k"


def test_call_no_auth_for_pricing():
    s = FakeSession([FakeResp(200, {"status": "SUCCESS", "pricing": {}})])
    PorkbunClient(None, None, session=s).call("/pricing/get", {}, auth=False)
    assert "apikey" not in s.calls[0][1]["json"]
    assert "Idempotency-Key" not in s.calls[0][1]["headers"]


def test_call_auth_without_keys_raises():
    with pytest.raises(RuntimeError, match="PORKBUN_API_KEY"):
        PorkbunClient(None, None, session=FakeSession([])).call("/ping")


def test_error_on_http_200_status_error():
    body = {"status": "ERROR", "code": "RATE_LIMIT_EXCEEDED", "message": "slow down",
            "next_action": {"hint": "wait 10s", "retryable": True}}
    s = FakeSession([FakeResp(200, body)])
    with pytest.raises(PorkbunError) as e:
        PorkbunClient("a", "b", session=s).call("/x")
    assert e.value.code == "RATE_LIMIT_EXCEEDED"
    assert e.value.retryable is True
    assert "slow down" in str(e.value) and "wait 10s" in str(e.value)


def test_error_on_http_400():
    s = FakeSession([FakeResp(400, {"status": "ERROR", "code": "COST_MISMATCH", "message": "expected 973"})])
    with pytest.raises(PorkbunError) as e:
        PorkbunClient("a", "b", session=s).call("/x")
    assert e.value.http_status == 400 and e.value.code == "COST_MISMATCH"


def test_error_non_json():
    s = FakeSession([FakeResp(502, ValueError("not json"))])
    with pytest.raises(PorkbunError) as e:
        PorkbunClient("a", "b", session=s).call("/x")
    assert e.value.http_status == 502


def test_network_error():
    import requests

    s = FakeSession([requests.ConnectionError("dns fail")])
    with pytest.raises(PorkbunError) as e:
        PorkbunClient("a", "b", session=s).call("/x")
    assert e.value.code == "NETWORK" and e.value.retryable is True


def test_get_keys(monkeypatch):
    monkeypatch.delenv("PORKBUN_API_KEY", raising=False)
    monkeypatch.delenv("PORKBUN_SECRET_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="PORKBUN_SECRET_API_KEY"):
        get_keys()
    monkeypatch.setenv("PORKBUN_API_KEY", " pk1_sb_a ")
    monkeypatch.setenv("PORKBUN_SECRET_API_KEY", "sk1_sb_b")
    assert get_keys() == ("pk1_sb_a", "sk1_sb_b")


# ── guard ────────────────────────────────────────────────────────────

from cli_anything.porkbun.core.guard import (  # noqa: E402
    AuditLog,
    GuardConfig,
    GuardError,
    check_mode,
    check_spend,
    idempotency_key,
    key_mode,
)


def test_key_mode():
    assert key_mode("pk1_sb_abc") == "sandbox"
    assert key_mode("pk1_abc") == "live"


def test_check_mode():
    with pytest.raises(GuardError, match="--live"):
        check_mode("pk1_abc", live_flag=False)
    assert check_mode("pk1_abc", live_flag=True) == "live"
    with pytest.raises(GuardError):
        check_mode("pk1_sb_abc", live_flag=True)
    assert check_mode("pk1_sb_abc", live_flag=False) == "sandbox"


def test_guard_config_load(tmp_path):
    assert GuardConfig.load(tmp_path / "nope.json") == GuardConfig(None, None)
    p = tmp_path / "c.json"
    p.write_text('{"max_order_cents": 2000, "daily_spend_cap_cents": 5000}')
    assert GuardConfig.load(p) == GuardConfig(2000, 5000)


def test_check_spend_live_needs_caps():
    with pytest.raises(GuardError, match="max_order_cents"):
        check_spend(GuardConfig(None, None), "live", 973, 0)
    with pytest.raises(GuardError):
        check_spend(GuardConfig(2000, None), "live", 973, 0)
    check_spend(GuardConfig(None, None), "sandbox", 973, 0)


def test_check_spend_caps():
    cfg = GuardConfig(1000, 1500)
    check_spend(cfg, "live", 1000, 0)
    with pytest.raises(GuardError, match="max_order"):
        check_spend(cfg, "live", 1001, 0)
    with pytest.raises(GuardError, match="daily"):
        check_spend(cfg, "live", 600, 1000)
    with pytest.raises(GuardError):
        check_spend(cfg, "sandbox", 1001, 0)


def test_audit_spent_today(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    log.append({"action": "domain.register", "mode": "live", "cost": 973, "ok": True})
    log.append({"action": "domain.renew", "mode": "live", "cost": 1000, "ok": True})
    log.append({"action": "domain.renew", "mode": "live", "cost": 5000, "ok": False})
    log.append({"action": "domain.register", "mode": "sandbox", "cost": 999, "ok": True})
    log.append({"action": "domain.auto_renew", "mode": "live", "ok": True})
    assert log.spent_today("live") == 1973
    assert log.spent_today("sandbox") == 999
    assert len(log.read(limit=2)) == 2 and "ts" in log.read()[0]


def test_idempotency_key_ignores_secrets():
    a = idempotency_key("/domain/create/x.com", {"cost": 973, "apikey": "1", "secretapikey": "2"}, "2026-12-03")
    b = idempotency_key("/domain/create/x.com", {"cost": 973, "apikey": "9", "secretapikey": "9"}, "2026-12-03")
    c = idempotency_key("/domain/create/x.com", {"cost": 974}, "2026-12-03")
    assert a == b != c and a.startswith("cli-")


# ── reports ──────────────────────────────────────────────────────────

from datetime import date  # noqa: E402

from cli_anything.porkbun.core.reports import renewal_forecast  # noqa: E402


def test_renewal_forecast():
    domains = [
        {"domain": "a.com", "tld": "com", "expireDate": "2027-01-10 12:00:00", "autoRenew": 1},
        {"domain": "b.io", "tld": "io", "expireDate": "2027-03-01 00:00:00", "autoRenew": 0},
        {"domain": "c.com", "tld": "com", "expireDate": "2028-06-01 00:00:00", "autoRenew": 1},
        {"domain": "d.zz", "tld": "zz", "expireDate": "2027-01-01 00:00:00", "autoRenew": 1},
    ]
    pricing = {"com": {"renewal": "10.37"}, "io": {"renewal": "45.00"}}
    r = renewal_forecast(domains, pricing, days=120, today=date(2026, 12, 3))
    names = [d["domain"] for d in r["domains"]]
    assert names == ["d.zz", "a.com", "b.io"]
    assert r["total_cents"] == 1037 + 4500
    assert r["auto_renew_cents"] == 1037
    assert r["unknown_tld"] == ["d.zz"]
    assert r["domains"][2]["auto_renew"] is False
