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
    new_key,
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
    log.append({"action": "domain.renew", "mode": "live", "cost": 5000, "ok": False, "outcome": "failed"})
    log.append({"action": "domain.register", "mode": "sandbox", "cost": 999, "ok": True})
    log.append({"action": "domain.auto_renew", "mode": "live", "ok": True})
    assert log.spent_today("live") == 1973
    assert log.spent_today("sandbox") == 999
    assert len(log.read(limit=2)) == 2 and "ts" in log.read()[0]
    # No outcome recorded = not known to have failed: stays reserved.
    log.append({"action": "domain.renew", "mode": "live", "cost": 70, "ok": False})
    assert log.spent_today("live") == 2043


def test_new_key_random():
    a, b = new_key(), new_key()
    assert a != b and a.startswith("cli-")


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


# ── CLI (Click runner, fake client) ──────────────────────────────────

import json  # noqa: E402

from click.testing import CliRunner  # noqa: E402

from cli_anything.porkbun import porkbun_cli  # noqa: E402


class FakeClient:
    def __init__(self):
        self.responses = []
        self.calls = []

    def queue(self, *bodies):
        self.responses.extend(bodies)

    def call(self, path, body=None, auth=True, idempotency_key=None):
        self.calls.append((path, dict(body or {}), auth, idempotency_key))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLI_ANYTHING_PORKBUN_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def fake(monkeypatch, home):
    client = FakeClient()
    monkeypatch.setenv("PORKBUN_API_KEY", "pk1_sb_test")
    monkeypatch.setenv("PORKBUN_SECRET_API_KEY", "sk1_sb_test")
    monkeypatch.setattr(porkbun_cli, "_client_factory", lambda a, s: client)
    return client


def run(*args):
    return CliRunner().invoke(porkbun_cli.cli, ["--json", *args])


CHECK_OK = {"status": "SUCCESS", "response": {
    "avail": "yes", "price": "9.73", "regularPrice": "11.08", "premium": "no",
    "firstYearPromo": "yes", "minDuration": 1,
    "additional": {"renewal": {"price": "11.08"}}}}
QUOTE_OK = {"status": "SUCCESS", "dryRun": True, "wouldSucceed": True, "operation": "registration",
            "domain": "x.com", "cost": 973, "costDisplay": "$9.73", "balance": 100000,
            "sufficientFunds": True, "withinMonthlySpendLimit": True, "message": "ok"}
ORDER_OK = {"status": "SUCCESS", "domain": "x.com", "cost": 973, "orderId": 42, "balance": 99027}


def test_missing_keys_json_error(monkeypatch, home):
    monkeypatch.delenv("PORKBUN_API_KEY", raising=False)
    r = run("status")
    assert r.exit_code == 1 and "PORKBUN_API_KEY" in json.loads(r.output)["error"]


def test_live_key_blocked(monkeypatch, fake):
    monkeypatch.setenv("PORKBUN_API_KEY", "pk1_live")
    r = run("domain", "check", "x.com")
    assert r.exit_code == 1 and "--live" in r.output and fake.calls == []


def test_status(fake):
    fake.queue({"status": "SUCCESS", "credentialsValid": True, "account": "u", "scopes": ["full"]})
    out = json.loads(run("status").output)
    assert out["mode"] == "sandbox" and out["credentials_valid"] is True


def test_price_list_no_auth(fake):
    fake.queue({"status": "SUCCESS", "pricing": {"com": {"registration": "9.73", "renewal": "11.08", "transfer": "9.73"}}})
    out = json.loads(run("price", "list", "--tld", "com,io").output)
    path, body, auth, _ = fake.calls[0]
    assert (path, auth) == ("/pricing/get", False) and body == {"tlds": ["com", "io"]}
    assert out["pricing"]["com"]["renewal"] == "11.08"


def test_price_list_works_without_keys(monkeypatch, home):
    client = FakeClient()
    client.queue({"status": "SUCCESS", "pricing": {}})
    monkeypatch.delenv("PORKBUN_API_KEY", raising=False)
    monkeypatch.setattr(porkbun_cli, "_client_factory", lambda a, s: client)
    assert run("price", "list").exit_code == 0


def test_domain_check(fake):
    fake.queue(CHECK_OK)
    out = json.loads(run("domain", "check", "X.com").output)
    assert fake.calls[0][0] == "/domain/checkDomain/x.com"
    assert out["available"] is True and out["price_cents"] == 973
    assert out["renewal_cents"] == 1108 and out["premium"] is False


def test_register_dry_run_uses_server_quote(fake):
    fake.queue(CHECK_OK, QUOTE_OK)
    out = json.loads(run("domain", "register", "x.com", "--dry-run").output)
    path, body, _, _ = fake.calls[1]
    assert path == "/domain/create/x.com"
    assert body["dryRun"] is True and body["cost"] == 973 and body["agreeToTerms"] == "yes"
    assert out["dry_run"] is True and out["cost"] == 973 and out["cost_display"] == "9.73 USD"
    assert len(fake.calls) == 2


def test_register_unavailable(fake):
    fake.queue({"status": "SUCCESS", "response": {**CHECK_OK["response"], "avail": "no"}})
    r = run("domain", "register", "x.com", "--yes")
    assert r.exit_code == 1 and "not available" in r.output and len(fake.calls) == 1


def test_register_premium_refused(fake):
    fake.queue({"status": "SUCCESS", "response": {**CHECK_OK["response"], "premium": "yes"}})
    r = run("domain", "register", "x.com", "--yes")
    assert r.exit_code == 1 and "premium" in r.output.lower()


def test_register_quote_would_fail(fake):
    fake.queue(CHECK_OK, {**QUOTE_OK, "wouldSucceed": False, "sufficientFunds": False,
                          "message": "Insufficient funds"})
    r = run("domain", "register", "x.com", "--yes")
    assert r.exit_code == 1 and "Insufficient funds" in r.output and len(fake.calls) == 2


def test_register_needs_yes(fake):
    fake.queue(CHECK_OK, QUOTE_OK)
    r = run("domain", "register", "x.com")
    assert r.exit_code == 1 and "--yes" in r.output and "9.73 USD" in r.output
    assert len(fake.calls) == 2


def test_register_max_price(fake):
    fake.queue(CHECK_OK, QUOTE_OK)
    r = run("domain", "register", "x.com", "--max-price", "9.00", "--yes")
    assert r.exit_code == 1 and "max-price" in r.output and len(fake.calls) == 2


def test_register_success_audits(fake, home):
    fake.queue(CHECK_OK, QUOTE_OK, ORDER_OK)
    r = run("domain", "register", "x.com", "--yes", "--no-whois-privacy")
    out = json.loads(r.output)
    assert out["orderId"] == 42
    path, body, _, key = fake.calls[2]
    assert body == {"cost": 973, "agreeToTerms": "yes", "whoisPrivacy": False}
    assert key.startswith("cli-")
    entry = porkbun_cli.AuditLog(home / "audit.jsonl").read()[-1]
    assert entry["action"] == "domain.register" and entry["cost"] == 973
    assert entry["ok"] is True and entry["order_id"] == 42


def test_register_failure_audited(fake, home):
    fake.queue(CHECK_OK, QUOTE_OK, porkbun_cli.PorkbunError("boom", code="COST_MISMATCH"))
    r = run("domain", "register", "x.com", "--yes")
    assert r.exit_code == 1
    entry = porkbun_cli.AuditLog(home / "audit.jsonl").read()[-1]
    assert entry["ok"] is False and "COST_MISMATCH" in entry["error"]


def test_register_daily_cap(fake, home):
    (home / "config.json").write_text('{"max_order_cents": 2000, "daily_spend_cap_cents": 1500}')
    porkbun_cli.AuditLog(home / "audit.jsonl").append(
        {"action": "domain.renew", "mode": "sandbox", "cost": 1000, "ok": True})
    fake.queue(CHECK_OK, QUOTE_OK)
    r = run("domain", "register", "x.com", "--yes")
    assert r.exit_code == 1 and "daily" in r.output and len(fake.calls) == 2


def test_live_register_without_caps(monkeypatch, fake):
    monkeypatch.setenv("PORKBUN_API_KEY", "pk1_live")
    fake.queue(CHECK_OK, QUOTE_OK)
    r = CliRunner().invoke(porkbun_cli.cli, ["--json", "--live", "domain", "register", "x.com", "--yes"])
    assert r.exit_code == 1 and "max_order_cents" in r.output


def test_renew_uses_renewal_price(fake):
    fake.queue(CHECK_OK, {**QUOTE_OK, "operation": "renewal", "cost": 1108},
               {"status": "SUCCESS", "domain": "x.com", "cost": 1108, "orderId": 7,
                "expirationDate": "2028-01-01"})
    out = json.loads(run("domain", "renew", "x.com", "--yes").output)
    assert fake.calls[1][0] == "/domain/renew/x.com" and fake.calls[1][1]["cost"] == 1108
    assert fake.calls[2][1] == {"cost": 1108}
    assert out["expirationDate"] == "2028-01-01"


def test_auto_renew(fake, home):
    fake.queue({"status": "SUCCESS", "results": {"x.com": {"status": "SUCCESS"}}})
    r = run("domain", "auto-renew", "x.com", "off")
    assert r.exit_code == 0
    assert fake.calls[0][:2] == ("/domain/updateAutoRenew/x.com", {"status": "off"})
    assert porkbun_cli.AuditLog(home / "audit.jsonl").read()[-1]["action"] == "domain.auto_renew"


def test_auto_renew_logs_pending_and_retry_replays_key(fake, home):
    # Same path as purchases: pending row first, unknown on a network error,
    # and the retry reuses that key instead of sending a second change.
    fake.queue(porkbun_cli.PorkbunError("Could not reach Porkbun", code="NETWORK"))
    assert run("domain", "auto-renew", "x.com", "on").exit_code == 1
    rows = porkbun_cli.AuditLog(home / "audit.jsonl").read()
    assert [r.get("outcome") for r in rows] == ["pending", "unknown"]
    key = fake.calls[-1][3]
    fake.queue({"status": "SUCCESS"})
    assert run("domain", "auto-renew", "x.com", "on").exit_code == 0
    assert fake.calls[-1][3] == key


def test_legacy_open_row_blocks_until_resolved(fake, home):
    # A row from before request_id existed: timed-out auto-renew, ok false, no key.
    import datetime as dt
    ts = dt.datetime.now(dt.timezone.utc).isoformat()
    (home / "audit.jsonl").write_text(json.dumps(
        {"ts": ts, "action": "domain.auto_renew", "mode": "sandbox", "domain": "x.com",
         "state": "on", "ok": False, "error": "timed out"}) + "\n")
    r = run("domain", "auto-renew", "x.com", "on", "--yes")
    assert r.exit_code == 1 and "before request ids existed" in r.output and fake.calls == []
    assert run("audit", "resolve", "--key", "row-0", "--outcome", "failed").exit_code == 0
    fake.queue({"status": "SUCCESS"})
    assert run("domain", "auto-renew", "x.com", "on", "--yes").exit_code == 0
    assert len(fake.calls) == 1


def test_audit_resolve_runs_under_spend_lock(fake, home, monkeypatch):
    import contextlib
    events = []

    @contextlib.contextmanager
    def tracking(path):
        events.append("lock")
        yield
        events.append("unlock")

    fake.queue(porkbun_cli.PorkbunError("Could not reach Porkbun", code="NETWORK"))
    run("domain", "auto-renew", "x.com", "on")
    key = fake.calls[-1][3]
    monkeypatch.setattr(porkbun_cli, "spend_lock", tracking)
    real = porkbun_cli.AuditLog.append
    monkeypatch.setattr(porkbun_cli.AuditLog, "append",
                        lambda self, row: events.append("append") or real(self, row))
    assert run("audit", "resolve", "--key", key, "--outcome", "failed").exit_code == 0
    assert events == ["lock", "append", "unlock"]


def test_auto_renew_dry_run(fake):
    out = json.loads(run("domain", "auto-renew", "x.com", "on", "--dry-run").output)
    assert out["dry_run"] is True and fake.calls == []


def test_domain_list_pages(fake):
    page1 = [{"domain": f"d{i}.com"} for i in range(1000)]
    fake.queue({"status": "SUCCESS", "domains": page1}, {"status": "SUCCESS", "domains": [{"domain": "z.com"}]})
    out = json.loads(run("domain", "list", "--expiring-within-days", "30").output)
    assert out["count"] == 1001
    assert fake.calls[0][1] == {"start": 0, "expiringWithinDays": 30}
    assert fake.calls[1][1]["start"] == 1000


def test_report_renewals(fake):
    fake.queue(
        {"status": "SUCCESS", "domains": [{"domain": "a.com", "tld": "com",
                                           "expireDate": "2000-01-01 00:00:00", "autoRenew": 1}]},
        {"status": "SUCCESS", "pricing": {"com": {"renewal": "11.08"}}},
    )
    out = json.loads(run("report", "renewals", "--days", "30").output)
    assert out["total_cents"] == 1108 and out["total_display"] == "11.08 USD"


def test_audit_list(fake, home):
    porkbun_cli.AuditLog(home / "audit.jsonl").append({"action": "x", "ok": True})
    assert json.loads(run("audit", "list").output)["count"] == 1


def test_register_requotes_when_server_cost_differs(fake):
    first = {**QUOTE_OK, "wouldSucceed": False, "cost": 1946, "message": "COST_MISMATCH"}
    second = {**QUOTE_OK, "cost": 1946}
    fake.queue({"status": "SUCCESS", "response": {**CHECK_OK["response"], "minDuration": 1}}, first, second)
    out = json.loads(run("domain", "register", "x.com", "--dry-run").output)
    assert fake.calls[2][1]["cost"] == 1946 and out["cost"] == 1946


# ── codex review fixes ───────────────────────────────────────────────


def test_spend_lock_is_exclusive(tmp_path):
    fcntl = pytest.importorskip("fcntl")
    from cli_anything.porkbun.core.guard import spend_lock

    lock = tmp_path / "spend.lock"
    with spend_lock(lock):
        with open(lock, "a+") as other:
            with pytest.raises(BlockingIOError):
                fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    with open(lock, "a+") as other:
        fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_purchase_cap_check_buy_and_audit_inside_lock(fake, home, monkeypatch):
    import contextlib

    events = []

    @contextlib.contextmanager
    def tracking_lock(path):
        events.append("lock")
        yield
        events.append("unlock")

    monkeypatch.setattr(porkbun_cli, "spend_lock", tracking_lock)
    real_spent = porkbun_cli.AuditLog.spent_today
    monkeypatch.setattr(porkbun_cli.AuditLog, "spent_today",
                        lambda self, m, **k: events.append("cap") or real_spent(self, m, **k))
    real_append = porkbun_cli.AuditLog.append
    monkeypatch.setattr(porkbun_cli.AuditLog, "append",
                        lambda self, e: events.append("audit") or real_append(self, e))
    fake.queue(CHECK_OK, QUOTE_OK, ORDER_OK)
    real_call = fake.call
    fake.call = lambda path, body=None, **k: events.append(
        "buy" if body and not body.get("dryRun") and "create" in path else "net") or real_call(path, body, **k)
    r = run("domain", "register", "x.com", "--yes")
    assert r.exit_code == 0, r.output
    # decide, check, quote, cap, buy and log all under one lock.
    assert events == ["lock", "net", "net", "cap", "audit", "buy", "audit", "unlock"]


def test_whois_privacy_sent_as_boolean(fake):
    # Porkbun OpenAPI CreateDomainRequest: whoisPrivacy {"type": "boolean"}.
    fake.queue(CHECK_OK, QUOTE_OK, ORDER_OK)
    run("domain", "register", "x.com", "--yes")
    assert fake.calls[2][1]["whoisPrivacy"] is True


# ── codex review round 2 ─────────────────────────────────────────────


def test_live_dry_run_without_caps_still_quotes(fake, monkeypatch):
    monkeypatch.setenv("PORKBUN_API_KEY", "pk1_live")
    fake.queue(CHECK_OK, QUOTE_OK)
    r = CliRunner().invoke(porkbun_cli.cli, ["--json", "--live", "domain", "register", "x.com", "--dry-run"])
    assert r.exit_code == 0, r.output
    out = json.loads(r.output)
    assert out["cost"] == 973 and out["allowed"] is False and "daily_spend_cap_cents" in out["blocked_by"]


def test_live_buy_without_caps_refused(fake, monkeypatch):
    monkeypatch.setenv("PORKBUN_API_KEY", "pk1_live")
    fake.queue(CHECK_OK, QUOTE_OK)
    r = CliRunner().invoke(porkbun_cli.cli, ["--json", "--live", "domain", "register", "x.com", "--yes"])
    assert r.exit_code == 1 and "daily_spend_cap_cents" in r.output and len(fake.calls) == 2


def test_network_error_purchase_counts_as_unknown(fake, home):
    fake.queue(CHECK_OK, QUOTE_OK, porkbun_cli.PorkbunError("Could not reach Porkbun", code="NETWORK"))
    run("domain", "register", "x.com", "--yes")
    log = porkbun_cli.AuditLog(home / "audit.jsonl")
    e = log.read()[-1]
    assert e["outcome"] == "unknown" and e["idempotency_key"].startswith("cli-")
    assert log.spent_today("sandbox") == 973


def test_4xx_purchase_counts_as_failed(fake, home):
    fake.queue(CHECK_OK, QUOTE_OK, porkbun_cli.PorkbunError("bad", code="COST_MISMATCH", http_status=400))
    run("domain", "register", "x.com", "--yes")
    log = porkbun_cli.AuditLog(home / "audit.jsonl")
    assert log.read()[-1]["outcome"] == "failed" and log.spent_today("sandbox") == 0


def test_spent_today_settles_unknown_and_dedups_orders(tmp_path):
    log = porkbun_cli.AuditLog(tmp_path / "a.jsonl")
    base = {"action": "domain.register", "mode": "live", "cost": 1000}
    log.append({**base, "ok": False, "outcome": "unknown", "idempotency_key": "k1"})
    assert log.spent_today("live") == 1000
    log.append({**base, "ok": True, "order_id": 7, "idempotency_key": "k1"})
    log.append({**base, "ok": True, "order_id": 7, "idempotency_key": "k1"})  # replay
    assert log.spent_today("live") == 1000


def test_purchase_not_sent_when_audit_unwritable(fake, home, monkeypatch):
    fake.queue(CHECK_OK, QUOTE_OK)

    def boom(self, entry):
        raise OSError("disk full")

    monkeypatch.setattr(porkbun_cli.AuditLog, "append", boom)
    r = run("domain", "register", "x.com", "--yes")
    assert r.exit_code != 0
    assert all(c[1].get("dryRun") for c in fake.calls[1:])  # quote only, no buy


def test_spent_today_pending_and_unknown_same_key_count_once(tmp_path):
    log = porkbun_cli.AuditLog(tmp_path / "a.jsonl")
    base = {"action": "domain.renew", "mode": "live", "cost": 1100, "idempotency_key": "k1"}
    log.append({**base, "ok": False, "outcome": "pending"})
    log.append({**base, "ok": False, "outcome": "unknown"})
    assert log.spent_today("live") == 1100
    log.append({**base, "cost": 0, "ok": True, "order_id": 3})  # settled, keeps reserved cost
    assert log.spent_today("live") == 1100


def _age_audit(home, hours):
    from datetime import datetime, timedelta, timezone
    ts = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
    audit = home / "audit.jsonl"
    rows = [json.loads(x) for x in audit.read_text().splitlines()]
    for r in rows:
        r["ts"] = ts
    audit.write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_retry_after_midnight_replays_original_body_and_key(fake, home):
    fake.queue(CHECK_OK, QUOTE_OK, porkbun_cli.PorkbunError("Could not reach Porkbun", code="NETWORK"))
    run("domain", "register", "x.com", "--yes")
    first_path, first_body, _, first_key = fake.calls[-1]
    _age_audit(home, 2)  # e.g. 23:30 -> 01:30, another UTC day
    taken = {"status": "SUCCESS", "response": {**CHECK_OK["response"], "avail": "no"}}
    fake.queue(taken, {"status": "SUCCESS", "orderId": 9})  # first try went through  # no new quote, price may differ
    r = run("domain", "register", "x.com", "--yes")
    assert r.exit_code == 0, r.output
    assert fake.calls[-1] == (first_path, first_body, True, first_key)
    assert not any(c[1].get("dryRun") for c in fake.calls[3:])


def test_stale_open_purchase_blocks_retry(fake, home):
    fake.queue(CHECK_OK, QUOTE_OK, porkbun_cli.PorkbunError("Could not reach Porkbun", code="NETWORK"))
    run("domain", "register", "x.com", "--yes")
    key = fake.calls[-1][3]
    _age_audit(home, 30)
    n = len(fake.calls)
    fake.queue(CHECK_OK)
    r = run("domain", "register", "x.com", "--yes")
    assert r.exit_code == 1 and f"audit resolve --key {key}" in r.output
    assert all(c[1].get("dryRun") or "checkDomain" in c[0] for c in fake.calls[n:])
    r = run("audit", "resolve", "--key", key, "--outcome", "failed")
    assert r.exit_code == 0, r.output
    a = porkbun_cli.att.find(porkbun_cli.AuditLog(home / "audit.jsonl").attempts(), key)
    assert a.state == "failed" and not a.open


def test_replay_not_counted_twice_against_cap(fake, home):
    (home / "config.json").write_text(json.dumps({"daily_spend_cap_cents": 973}))
    fake.queue(CHECK_OK, QUOTE_OK, porkbun_cli.PorkbunError("Could not reach Porkbun", code="NETWORK"))
    run("domain", "register", "x.com", "--yes")
    fake.queue(CHECK_OK, {"status": "SUCCESS", "orderId": 9})
    r = run("domain", "register", "x.com", "--yes")
    assert r.exit_code == 0, r.output
    assert porkbun_cli.AuditLog(home / "audit.jsonl").spent_today("sandbox") == 973


@pytest.mark.parametrize("err,outcome", [
    (porkbun_cli.PorkbunError("Porkbun returned HTTP 200 with no JSON body", http_status=200), "unknown"),
    (porkbun_cli.PorkbunError("in use", code="IDEMPOTENCY_KEY_IN_USE", http_status=409), "unknown"),
    (porkbun_cli.PorkbunError("bad", code="INSUFFICIENT_FUNDS", http_status=402), "failed"),
])
def test_purchase_error_outcome(err, outcome):
    assert porkbun_cli._outcome(err) == outcome


def test_second_renew_after_success_gets_new_key(fake, home):
    renew_ok = {"status": "SUCCESS", "orderId": 1, "expirationDate": "2028-01-01"}
    quote = {**QUOTE_OK, "cost": 1108}
    for _ in range(2):
        fake.queue(CHECK_OK, quote, renew_ok)
        assert run("domain", "renew", "x.com", "--yes").exit_code == 0
    keys = [c[3] for c in fake.calls if c[3]]
    assert len(keys) == 2 and keys[0] != keys[1]


def test_failed_row_for_other_request_keeps_reservation(tmp_path):
    log = porkbun_cli.AuditLog(tmp_path / "a.jsonl")
    base = {"action": "domain.renew", "mode": "live", "idempotency_key": "K"}
    log.append({**base, "request_id": "r1", "cost": 1100, "ok": False, "outcome": "unknown"})
    log.append({**base, "request_id": "r2", "cost": 900, "ok": False, "outcome": "failed"})
    assert log.spent_today("live") == 1100
