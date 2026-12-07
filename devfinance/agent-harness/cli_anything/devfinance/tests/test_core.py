"""Unit tests for cli-anything-devfinance. No network, no sibling CLIs needed."""

import subprocess
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.core.money import d2, fmt, minor_to_decimal
from cli_anything.devfinance.core.runner import PartialSource, SourceError, run_cli


# ── model / money / runner ───────────────────────────────────────────


def test_line_roundtrip():
    line = Line("stripe", "revenue", "2026-12", "MRR", Decimal("1500.00"), "USD", True)
    assert Line.from_dict(line.to_dict()) == line
    assert line.to_dict()["amount"] == "1500.00"


def test_line_validates():
    with pytest.raises(ValueError):
        Line("x", "profit", "2026-12", "i", Decimal(1), "USD", False)
    with pytest.raises(ValueError):
        Line("x", "spend", "2026-1", "i", Decimal(1), "USD", False)
    assert Line("x", "spend", "2026-12", "i", Decimal(1), "usd", False).currency == "USD"


def test_d2():
    assert d2(Decimal("1489.075")) == "1489.08"
    assert d2(Decimal("-350")) == "-350.00"


def test_fmt_uses_currency_decimals():
    assert fmt(Decimal("1.234"), "KWD") == "1.234"
    assert fmt(Decimal("1500"), "jpy") == "1500"
    assert fmt(Decimal("1.005"), "USD") == "1.01"


def test_month_report_keeps_three_decimals():
    lines = [Line("stripe", "revenue", "2026-12", "mrr:kwd", Decimal("1.234"), "KWD", True)]
    r = month_report(lines, "KWD", {})
    assert r["revenue"] == {"KWD": "1.234"} and r["revenue_base"] == "1.234"


def test_minor_to_decimal():
    assert minor_to_decimal(150000, "usd") == Decimal("1500")
    assert str(minor_to_decimal(150000, "usd")) == "1500.00"
    assert minor_to_decimal(50000, "VND") == Decimal("50000")
    assert minor_to_decimal(1500, "kwd") == Decimal("1.5")


def _proc(code, stdout="", stderr=""):
    return lambda cmd, **kw: subprocess.CompletedProcess(cmd, code, stdout=stdout, stderr=stderr)


def test_run_cli_missing_exe():
    with pytest.raises(SourceError, match="pip install") as e:
        run_cli("cli-anything-stripe", ["report", "mrr"], which=lambda e: None)
    # Not in HKUDS main until its PR merges: hint points at the README install section.
    assert "PR #792" in str(e.value) and "README" in str(e.value)


def test_run_cli_parses_json_and_passes_json_flag():
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"], seen["kw"] = cmd, kw
        return subprocess.CompletedProcess(cmd, 0, stdout='{"ok": 1}', stderr="")

    assert run_cli("x", ["a"], run=fake_run, which=lambda e: "/bin/x") == {"ok": 1}
    assert seen["cmd"] == ["/bin/x", "--json", "a"]
    assert seen["kw"]["timeout"] == 120 and "shell" not in seen["kw"]


def test_run_cli_error_uses_json_error():
    with pytest.raises(SourceError, match="STRIPE_API_KEY"):
        run_cli("x", [], run=_proc(1, '{"error": "STRIPE_API_KEY not set"}'), which=lambda e: "/bin/x")


def test_run_cli_error_falls_back_to_stderr():
    with pytest.raises(SourceError, match="boom"):
        run_cli("x", [], run=_proc(2, "not json", "trace\nboom"), which=lambda e: "/bin/x")


def test_run_cli_bad_json():
    with pytest.raises(SourceError, match="JSON"):
        run_cli("x", [], run=_proc(0, "hello"), which=lambda e: "/bin/x")


def test_run_cli_timeout():
    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 120)

    with pytest.raises(SourceError, match="timed out"):
        run_cli("x", [], run=slow, which=lambda e: "/bin/x")


# ── sources ──────────────────────────────────────────────────────────

from cli_anything.devfinance.sources import SOURCES, hetzner, porkbun, stripe  # noqa: E402


def fake_run(outputs):
    calls = []

    def run(exe, args):
        calls.append((exe, list(args)))
        r = outputs[(exe, tuple(args))]
        if isinstance(r, Exception):
            raise r
        return r

    run.calls = calls
    return run


def test_registry():
    assert set(SOURCES) == {"stripe", "hetzner", "porkbun"}
    assert SOURCES["stripe"].EXE == "cli-anything-stripe"


def test_stripe_fetch():
    run = fake_run({("cli-anything-stripe", ("report", "mrr")): {"mrr": {"usd": 150000, "eur": 9900}}})
    lines = stripe.fetch(run, "2026-12")
    assert {(x.currency, x.amount) for x in lines} == {("USD", Decimal("1500")), ("EUR", Decimal("99"))}
    assert all(x.kind == "revenue" and x.estimate and x.item == "MRR" for x in lines)


def test_hetzner_fetch_and_unused():
    out = {"currency": "EUR",
           "servers": [{"id": 1, "name": "web", "status": "running", "monthly_gross": "4.51"},
                       {"id": 2, "name": "old", "status": "off", "monthly_gross": "4.51"}],
           "off_but_billed": [{"id": 2, "name": "old", "monthly_gross": "4.51"}]}
    run = fake_run({("cli-anything-hetzner", ("report", "cost")): out})
    lines = hetzner.fetch(run, "2026-12")
    assert [x.item for x in lines] == ["server:web", "server:old"]
    assert lines[0].currency == "EUR" and lines[0].amount == Decimal("4.51") and lines[0].kind == "spend"
    assert hetzner.unused(run, today=date(2026, 12, 3)) == [
        {"source": "hetzner", "item": "server:old", "reason": "powered off, still billed",
         "monthly": "4.51", "currency": "EUR"}]


def test_porkbun_fetch_amortizes():
    out = {"domains": [
        {"domain": "a.com", "expireDate": "2027-01-10", "auto_renew": True, "renewal_cents": 1200}]}
    run = fake_run({("cli-anything-porkbun", ("report", "renewals", "--days", "3660")): out})
    lines = porkbun.fetch(run, "2026-12")
    assert len(lines) == 1
    assert lines[0].amount == Decimal("1.00") and lines[0].currency == "USD" and lines[0].item == "domain:a.com"


def test_porkbun_fetch_unknown_price_is_partial_not_zero():
    out = {"domains": [
        {"domain": "a.com", "expireDate": "2027-01-10", "auto_renew": True, "renewal_cents": 1200},
        {"domain": "b.zz", "expireDate": "2027-02-01", "auto_renew": True, "renewal_cents": None}],
        "unknown_tld": ["b.zz"]}
    run = fake_run({("cli-anything-porkbun", ("report", "renewals", "--days", "3660")): out})
    with pytest.raises(PartialSource) as e:
        porkbun.fetch(run, "2026-12")
    assert [x.item for x in e.value.lines] == ["domain:a.com"]
    assert "b.zz" in str(e.value)


def test_porkbun_unused_window():
    out = {"domains": [
        {"domain": "soon.com", "expireDate": "2027-01-02", "auto_renew": True, "renewal_cents": 1200},
        {"domain": "later.com", "expireDate": "2027-03-03", "auto_renew": True, "renewal_cents": 1200},
        {"domain": "manual.com", "expireDate": "2027-01-02", "auto_renew": False, "renewal_cents": 1200},
    ]}
    run = fake_run({("cli-anything-porkbun", ("report", "renewals", "--days", "3660")): out})
    got = porkbun.unused(run, today=date(2026, 12, 3))
    assert got == [{"source": "porkbun", "item": "domain:soon.com",
                    "reason": "auto-renews 2027-01-02, still used?", "monthly": "1.00", "currency": "USD"}]


# ── config / snapshots / reports ─────────────────────────────────────

from cli_anything.devfinance.core.config import Config  # noqa: E402
from cli_anything.devfinance.core.reports import burn, month_report, runway, to_base  # noqa: E402
from cli_anything.devfinance.core.snapshots import latest_per_month, load_all, missing_sources, save  # noqa: E402


def L(src, kind, amt, cur="USD", est=True, month="2026-12"):
    return Line(src, kind, month, "i", Decimal(amt), cur, est)


def test_config_defaults_and_load(tmp_path):
    c = Config.load(tmp_path / "missing.json")
    assert c.base_currency == "USD" and c.fx == {} and c.cash is None
    assert c.sources == ["stripe", "hetzner", "porkbun"]
    p = tmp_path / "c.json"
    p.write_text('{"base_currency": "eur", "fx": {"usd": "0.92"}, '
                 '"cash": {"amount": "12000", "currency": "eur"}, "sources": ["stripe"]}')
    c = Config.load(p)
    assert c.base_currency == "EUR" and c.fx == {"USD": Decimal("0.92")}
    assert c.cash == (Decimal("12000"), "EUR") and c.sources == ["stripe"]


def test_config_rejects_unknown_source(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"sources": ["stripe", "paypal"]}')
    with pytest.raises(ValueError, match="paypal"):
        Config.load(p)


def test_to_base():
    assert to_base({"USD": Decimal("10"), "EUR": Decimal("10")}, "USD", {"EUR": Decimal("1.1")}) == (Decimal("21.0"), [])
    total, missing = to_base({"EUR": Decimal("10")}, "USD", {})
    assert total is None and missing == ["EUR"]


def test_month_report_with_fx():
    lines = [L("stripe", "revenue", "1500"), L("hetzner", "spend", "9.02", "EUR"), L("porkbun", "spend", "1.00")]
    r = month_report(lines, "USD", {"EUR": Decimal("1.10")})
    assert r["revenue"] == {"USD": "1500.00"}
    assert r["spend"] == {"EUR": "9.02", "USD": "1.00"}
    assert r["net_base"] == "1489.08" and r["missing_fx"] == [] and r["estimate"] is True
    assert r["by_source"]["hetzner"] == {"revenue": {}, "spend": {"EUR": "9.02"}}


def test_month_report_missing_fx():
    r = month_report([L("hetzner", "spend", "9.02", "EUR")], "USD", {})
    assert r["net_base"] is None and r["missing_fx"] == ["EUR"]


def test_burn_and_runway():
    snaps = {m: {"lines": [L("x", "spend", s, month=m).to_dict(), L("x", "revenue", r, month=m).to_dict()]}
             for m, s, r in [("2026-10", "300", "100"), ("2026-11", "500", "100"), ("2026-12", "400", "100")]}
    b = burn(snaps, 2, "USD", {})
    assert b["months_used"] == ["2026-11", "2026-12"]
    assert b["avg_spend_base"] == "450.00" and b["avg_revenue_base"] == "100.00"
    assert b["avg_net_base"] == "-350.00" and b["missing_fx"] == []
    assert runway(Decimal("7000"), Decimal("-350")) == {"months": "20.0", "status": "burning"}
    assert runway(Decimal("7000"), Decimal("10")) == {"months": None, "status": "profitable"}


def test_burn_missing_fx_and_empty():
    snaps = {"2026-12": {"lines": [L("h", "spend", "9", "EUR").to_dict()]}}
    b = burn(snaps, 3, "USD", {})
    assert b["avg_net_base"] is None and b["missing_fx"] == ["EUR"]
    assert burn({}, 3, "USD", {})["months_used"] == []


def test_missing_sources_uses_coverage_and_legacy_fallback(tmp_path):
    save(tmp_path, [L("stripe", "revenue", "1")], {}, datetime(2026, 11, 3, tzinfo=timezone.utc),
         sources=["stripe"])
    snap = load_all(tmp_path)[0]
    assert snap["sources"] == ["stripe"]
    assert missing_sources(snap, ["stripe"]) == []
    assert missing_sources(snap, ["stripe", "hetzner"]) == ["hetzner"]
    legacy = {"lines": [{"source": "stripe"}], "errors": {"porkbun": "down"}}
    assert missing_sources(legacy, ["stripe", "porkbun", "hetzner"]) == ["hetzner", "porkbun"]


def test_snapshots_roundtrip(tmp_path):
    p = save(tmp_path, [L("stripe", "revenue", "1")], {"porkbun": "not installed"},
             datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc))
    assert p.name == "2026-12-03T10-00-00Z.json"
    save(tmp_path, [L("stripe", "revenue", "2")], {}, datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc))
    save(tmp_path, [L("stripe", "revenue", "3", month="2026-11")], {},
         datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc))
    snaps = load_all(tmp_path)
    assert [s["taken_at"][:10] for s in snaps] == ["2026-11-30", "2026-12-03", "2026-12-04"]
    assert snaps[1]["errors"] == {"porkbun": "not installed"}
    latest = latest_per_month(snaps)
    assert list(latest) == ["2026-11", "2026-12"]
    assert latest["2026-12"]["lines"][0]["amount"] == "2"


# ── CLI (Click runner, fake sibling CLIs) ────────────────────────────

import json  # noqa: E402

from click.testing import CliRunner  # noqa: E402

from cli_anything.devfinance import devfinance_cli  # noqa: E402

STRIPE_OUT = {"mrr": {"usd": 150000}}
HETZNER_OUT = {"currency": "EUR",
               "servers": [{"id": 1, "name": "web", "status": "running", "monthly_gross": "4.51"},
                           {"id": 2, "name": "old", "status": "off", "monthly_gross": "4.51"}],
               "off_but_billed": [{"id": 2, "name": "old", "monthly_gross": "4.51"}]}
PORKBUN_OUT = {"domains": [{"domain": "a.com", "expireDate": "2026-12-20", "auto_renew": True,
                            "renewal_cents": 1200}]}
ALL_OUT = {
    ("cli-anything-stripe", ("report", "mrr")): STRIPE_OUT,
    ("cli-anything-hetzner", ("report", "cost")): HETZNER_OUT,
    ("cli-anything-porkbun", ("report", "renewals", "--days", "3660")): PORKBUN_OUT,
}
NOW = datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLI_ANYTHING_DEVFINANCE_HOME", str(tmp_path))
    monkeypatch.setattr(devfinance_cli, "_now", lambda: NOW)
    return tmp_path


def use(monkeypatch, outputs):
    run = fake_run(outputs)
    monkeypatch.setattr(devfinance_cli, "_run", run)
    return run


def cli(*args):
    return CliRunner().invoke(devfinance_cli.cli, ["--json", *args])


def write_config(home, **kw):
    (home / "config.json").write_text(json.dumps(kw))


def test_sources(monkeypatch, home):
    monkeypatch.setattr(devfinance_cli, "_which", lambda exe: "/bin/x" if "stripe" in exe else None)
    out = json.loads(cli("sources").output)["data"]
    by = {r["name"]: r for r in out}
    assert by["stripe"]["installed"] is True and by["hetzner"]["installed"] is False
    assert by["stripe"]["enabled"] is True and "pip install" in by["hetzner"]["install"]


def test_pull_saves_snapshot_and_keeps_errors(monkeypatch, home):
    outputs = dict(ALL_OUT)
    outputs[("cli-anything-porkbun", ("report", "renewals", "--days", "3660"))] = SourceError(
        "cli-anything-porkbun", "not installed")
    use(monkeypatch, outputs)
    r = cli("pull")
    assert r.exit_code == 0, r.output
    out = json.loads(r.output)
    assert out["month"] == "2026-12" and out["lines"] == 3
    assert out["by_source"] == {"stripe": 1, "hetzner": 2}
    assert "not installed" in out["errors"]["porkbun"]
    assert (home / "snapshots" / "2026-12-03T10-00-00Z.json").is_file()


def test_pull_partial_source_keeps_lines_and_marks_incomplete(monkeypatch, home):
    outputs = dict(ALL_OUT)
    outputs[("cli-anything-porkbun", ("report", "renewals", "--days", "3660"))] = {
        "domains": PORKBUN_OUT["domains"] + [
            {"domain": "b.zz", "expireDate": "2027-02-01", "auto_renew": True, "renewal_cents": None}],
        "unknown_tld": ["b.zz"]}
    use(monkeypatch, outputs)
    out = json.loads(cli("pull").output)
    assert out["by_source"]["porkbun"] == 1 and "b.zz" in out["errors"]["porkbun"]
    rep = json.loads(cli("report", "month").output)
    assert rep["complete"] is False and "porkbun" in rep["source_errors"]
    b = json.loads(cli("report", "burn", "--months", "1").output)
    assert b["months_used"] == [] and "2026-12" in b["incomplete_months"]


def test_pull_only_selected_source(monkeypatch, home):
    run = use(monkeypatch, ALL_OUT)
    out = json.loads(cli("pull", "--source", "stripe").output)
    assert out["by_source"] == {"stripe": 1} and [c[0] for c in run.calls] == ["cli-anything-stripe"]
    # Enabled sources left out are recorded, so the month is not read as complete.
    assert set(out["errors"]) == {"hetzner", "porkbun"}
    assert json.loads(cli("report", "month").output)["complete"] is False


def test_month_pulled_before_source_enabled_left_out_of_burn(monkeypatch, home):
    write_config(home, sources=["stripe"])
    use(monkeypatch, ALL_OUT)
    monkeypatch.setattr(devfinance_cli, "_now", lambda: NOW.replace(month=11))
    cli("pull")
    write_config(home, sources=["stripe", "hetzner"])
    monkeypatch.setattr(devfinance_cli, "_now", lambda: NOW)
    cli("pull")
    b = json.loads(cli("report", "burn", "--months", "2").output)
    assert b["months_used"] == ["2026-12"] and b["incomplete_months"] == {"2026-11": ["hetzner"]}
    nov = json.loads(cli("report", "month", "--month", "2026-11").output)
    assert nov["complete"] is False and "enabled after" in nov["source_errors"]["hetzner"]


def test_pull_repeated_source_fetched_once(monkeypatch, home):
    write_config(home, sources=["stripe", "stripe"])
    run = use(monkeypatch, ALL_OUT)
    out = json.loads(cli("pull", "--source", "stripe", "--source", "stripe").output)
    assert out["lines"] == 1 and out["errors"] == {} and len(run.calls) == 1


def test_pull_all_fail(monkeypatch, home):
    use(monkeypatch, {k: SourceError(k[0], "boom") for k in ALL_OUT})
    r = cli("pull")
    assert r.exit_code == 1 and "No source" in json.loads(r.output)["error"]
    assert not (home / "snapshots").exists()


def test_report_month_needs_pull(home):
    r = cli("report", "month")
    assert r.exit_code == 1 and "pull" in json.loads(r.output)["error"]


def test_report_month(monkeypatch, home):
    write_config(home, fx={"EUR": "1.10"})
    use(monkeypatch, ALL_OUT)
    cli("pull")
    out = json.loads(cli("report", "month").output)
    # 1500 - (9.02 EUR * 1.10 + 1.00 USD) = 1489.08
    assert out["month"] == "2026-12" and out["net_base"] == "1489.08" and out["estimate"] is True


def test_report_runway_needs_cash(monkeypatch, home):
    use(monkeypatch, ALL_OUT)
    cli("pull")
    r = cli("report", "runway")
    assert r.exit_code == 1 and "cash" in json.loads(r.output)["error"]


def test_report_runway_burning(monkeypatch, home):
    write_config(home, fx={"EUR": "1.00"}, cash={"amount": "100", "currency": "USD"})
    use(monkeypatch, {**ALL_OUT, ("cli-anything-stripe", ("report", "mrr")): {"mrr": {}}})
    cli("pull")
    out = json.loads(cli("report", "runway").output)
    # spend 9.02 + 1.00 = 10.02/month, cash 100 -> 10.0 months
    assert out["status"] == "burning" and out["months"] == "10.0" and out["cash_base"] == "100.00"


def test_report_runway_missing_fx(monkeypatch, home):
    write_config(home, cash={"amount": "100", "currency": "USD"})
    use(monkeypatch, ALL_OUT)
    cli("pull")
    out = json.loads(cli("report", "runway").output)
    assert out["months"] is None and out["missing_fx"] == ["EUR"]


def test_report_burn(monkeypatch, home):
    write_config(home, fx={"EUR": "1.10"})
    use(monkeypatch, ALL_OUT)
    cli("pull")
    out = json.loads(cli("report", "burn", "--months", "3").output)
    assert out["months_used"] == ["2026-12"] and out["avg_net_base"] == "1489.08"


def test_find_unused(monkeypatch, home):
    use(monkeypatch, {**ALL_OUT, ("cli-anything-hetzner", ("report", "cost")): SourceError("h", "no token")})
    out = json.loads(cli("find", "unused").output)
    assert [r["item"] for r in out["data"]] == ["domain:a.com"]
    assert "no token" in out["errors"]["hetzner"]


FF = "cli-anything-firefly-iii"


def acct(cur):
    return {(FF, ("accounts", "get", "--id", "3")): {"data": {"id": "3", "attributes": {"currency_code": cur}}}}


def test_ledger_sync_dry_run_and_needs_yes(monkeypatch, home):
    run = use(monkeypatch, {**ALL_OUT, **acct("USD")})
    cli("pull")
    n = len(run.calls)
    out = json.loads(cli("ledger", "sync", "--firefly-account", "3", "--dry-run").output)
    assert out["dry_run"] is True and out["count"] == 1
    assert out["account_currency"] == "USD" and out["currency_ok"] is True and out["complete"] is True
    assert out["planned"][0]["description"] == "porkbun domain:a.com 2026-12"
    assert [c[1][:2] for c in run.calls[n:]] == [["accounts", "get"]]  # read only
    r = cli("ledger", "sync", "--firefly-account", "3")
    assert r.exit_code == 1 and "--yes" in r.output
    assert len(run.calls) == n + 1


def test_ledger_sync_currency_filter(monkeypatch, home):
    use(monkeypatch, {**ALL_OUT, **acct("EUR")})
    cli("pull")
    out = json.loads(cli("ledger", "sync", "--firefly-account", "3", "--currency", "EUR", "--dry-run").output)
    assert out["count"] == 2 and {p["amount"] for p in out["planned"]} == {"4.51"}


def test_ledger_sync_refuses_account_currency_mismatch(monkeypatch, home):
    run = use(monkeypatch, {**ALL_OUT, **acct("USD")})
    cli("pull")
    out = json.loads(cli("ledger", "sync", "--firefly-account", "3", "--currency", "EUR", "--dry-run").output)
    assert out["account_currency"] == "USD" and out["currency_ok"] is False
    r = cli("ledger", "sync", "--firefly-account", "3", "--currency", "EUR", "--yes")
    assert r.exit_code == 1 and "in USD, lines are EUR" in json.loads(r.output)["error"]
    assert not any(c[1][:2] == ["transactions", "create"] for c in run.calls)


def test_ledger_sync_refuses_partial_snapshot(monkeypatch, home):
    outputs = {**ALL_OUT, **acct("EUR")}
    outputs[("cli-anything-porkbun", ("report", "renewals", "--days", "3660"))] = SourceError("p", "down")
    run = use(monkeypatch, outputs)
    cli("pull")
    dry = json.loads(cli("ledger", "sync", "--firefly-account", "3", "--currency", "EUR", "--dry-run").output)
    assert dry["complete"] is False and "porkbun" in dry["source_errors"]
    r = cli("ledger", "sync", "--firefly-account", "3", "--currency", "EUR", "--yes")
    assert r.exit_code == 1 and "porkbun" in r.output and "--allow-partial" in r.output
    assert not any(c[1][:2] == ["transactions", "create"] for c in run.calls)
    monkeypatch.setattr(devfinance_cli, "_run", lambda exe, args: {"data": {"id": "1"}} if args[0] == "transactions"
                        else run(exe, args))
    out = json.loads(cli("ledger", "sync", "--firefly-account", "3", "--currency", "EUR", "--yes",
                         "--allow-partial").output)
    assert out["created"] == 2 and out["complete"] is False and "porkbun" in out["source_errors"]


def test_ledger_sync_yes(monkeypatch, home):
    base = ["transactions", "create", "--source-account", "3", "--type", "withdrawal", "--date", "2026-12-01"]
    web = (FF, tuple(base + ["--description", "hetzner server:web 2026-12", "--amount", "4.51",
                             "--category", "devfinance:hetzner", "--tags", "cli-anything-devfinance,hetzner",
                             "--notes", "estimate"]))
    old = (FF, tuple(base + ["--description", "hetzner server:old 2026-12", "--amount", "4.51",
                             "--category", "devfinance:hetzner", "--tags", "cli-anything-devfinance,hetzner",
                             "--notes", "estimate"]))
    run = use(monkeypatch, {**ALL_OUT, **acct("EUR"), web: {"data": {"id": "1"}},
                            old: SourceError(FF, "Request parameter error: Duplicate of transaction #9.")})
    cli("pull")
    r = cli("ledger", "sync", "--firefly-account", "3", "--currency", "EUR", "--yes")
    assert r.exit_code == 0, r.output
    out = json.loads(r.output)
    assert out["created"] == 1 and out["skipped_duplicate"] == 1 and out["failed"] == []
    assert run.calls[-2] == (web[0], list(web[1]))
    log = [json.loads(x) for x in (home / "audit.jsonl").read_text().splitlines()]
    assert [e["result"] for e in log] == ["created", "duplicate"]


def test_ledger_sync_skips_changed_estimate(monkeypatch, home):
    write_config(home, sources=["porkbun"])
    created = []

    def first(out):
        run = use(monkeypatch, {("cli-anything-porkbun", ("report", "renewals", "--days", "3660")): out,
                                **acct("USD")})
        monkeypatch.setattr(devfinance_cli, "_run", lambda exe, args: (created.append(args), {"data": {}})[1]
                            if args[0] == "transactions" else run(exe, args))

    first(PORKBUN_OUT)
    cli("pull")
    assert json.loads(cli("ledger", "sync", "--firefly-account", "3", "--yes").output)["created"] == 1
    moved = {"domains": [{**PORKBUN_OUT["domains"][0], "renewal_cents": 2400}]}
    first(moved)
    monkeypatch.setattr(devfinance_cli, "_now", lambda: NOW.replace(hour=11))
    cli("pull")
    dry = json.loads(cli("ledger", "sync", "--firefly-account", "3", "--dry-run").output)
    assert dry["count"] == 0
    assert dry["changed_since_booked"] == [
        {"description": "porkbun domain:a.com 2026-12", "booked": "1.00", "now": "2.00"}]
    out = json.loads(cli("ledger", "sync", "--firefly-account", "3", "--yes").output)
    assert out["created"] == 0 and len(created) == 1 and out["changed_since_booked"][0]["now"] == "2.00"


def test_ledger_sync_failure_exit_1(monkeypatch, home):
    use(monkeypatch, ALL_OUT)
    cli("pull")
    outputs = {**ALL_OUT, **acct("USD")}

    def run(exe, args):
        if args[:2] == ["transactions", "create"]:
            raise SourceError(FF, "Request failed: 500")
        return outputs[(exe, tuple(args))]

    monkeypatch.setattr(devfinance_cli, "_run", run)
    r = cli("ledger", "sync", "--firefly-account", "3", "--yes")
    assert r.exit_code == 1
    assert "500" in json.loads(r.output)["failed"][0]["error"]


def test_ledger_sync_firefly_not_configured(monkeypatch, home):
    use(monkeypatch, ALL_OUT)
    cli("pull")

    def run(exe, args):
        if exe == FF:
            raise SourceError(FF, "FIREFLY_III_BASE_URL and FIREFLY_III_PAT are required")
        return ALL_OUT[(exe, tuple(args))]

    monkeypatch.setattr(devfinance_cli, "_run", run)
    r = cli("ledger", "sync", "--firefly-account", "3", "--yes")
    assert r.exit_code == 1 and "FIREFLY_III" in json.loads(r.output)["error"]


def test_burn_skips_months_with_source_errors():
    good = {"lines": [L("x", "spend", "100", month="2026-11").to_dict()], "errors": {}}
    bad = {"lines": [L("x", "revenue", "500", month="2026-12").to_dict()], "errors": {"hetzner": "no token"}}
    b = burn({"2026-11": good, "2026-12": bad}, 3, "USD", {})
    assert b["months_used"] == ["2026-11"] and b["incomplete_months"] == {"2026-12": ["hetzner"]}
    assert b["avg_net_base"] == "-100.00"
    only_bad = burn({"2026-12": bad}, 3, "USD", {})
    assert only_bad["months_used"] == [] and only_bad["avg_net_base"] is None


def test_report_runway_incomplete(monkeypatch, home):
    write_config(home, fx={"EUR": "1.00"}, cash={"amount": "100", "currency": "USD"})
    outputs = dict(ALL_OUT)
    outputs[("cli-anything-hetzner", ("report", "cost"))] = SourceError("h", "no token")
    use(monkeypatch, outputs)
    cli("pull")
    out = json.loads(cli("report", "runway").output)
    # Hetzner spend missing -> would look profitable. Must not.
    assert out["status"] == "incomplete" and out["months"] is None
    assert out["incomplete_months"] == {"2026-12": ["hetzner"]}
    month = json.loads(cli("report", "month").output)
    assert month["complete"] is False and "hetzner" in month["source_errors"]


def test_minor_to_decimal_isk_ugx():
    # Stripe sends ISK/UGX x100 (docs.stripe.com/currencies special cases)
    assert minor_to_decimal(500, "ugx") == Decimal("5")
    assert minor_to_decimal(500, "isk") == Decimal("5")


def test_audit_list(home):
    assert json.loads(cli("audit", "list").output)["count"] == 0
