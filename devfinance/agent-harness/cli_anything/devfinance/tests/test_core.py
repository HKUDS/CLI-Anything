"""Unit tests for cli-anything-devfinance. No network, no sibling CLIs needed."""

import subprocess
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.core.money import fmt, minor_to_decimal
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


def test_fmt_two_decimals():
    assert fmt(Decimal("1489.075"), "USD") == "1489.08"
    assert fmt(Decimal("-350"), "EUR") == "-350.00"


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
    assert set(SOURCES) == {"stripe", "hetzner", "porkbun", "aws", "openai", "github", "vercel"}
    assert SOURCES["stripe"].EXE == "cli-anything-stripe"


def test_stripe_fetch():
    run = fake_run({("cli-anything-stripe", ("report", "mrr", "--by", "product")): {"by_product": [
        {"product": "prod_a", "name": "Pro", "project": "myapp", "currency": "usd", "mrr": 150000},
        {"product": "prod_b", "name": "EU", "project": None, "currency": "eur", "mrr": 9900}]}})
    lines = stripe.fetch(run, "2026-12")
    assert {(x.item, x.currency, x.amount, x.project) for x in lines} == {
        ("product:prod_a", "USD", Decimal("1500"), "myapp"), ("product:prod_b", "EUR", Decimal("99"), None)}
    assert all(x.kind == "revenue" and x.estimate for x in lines)


def test_hetzner_fetch_and_unused():
    out = {"currency": "EUR",
           "servers": [{"id": 1, "name": "web", "status": "running", "monthly_gross": "4.51"},
                       {"id": 2, "name": "old", "status": "off", "monthly_gross": "4.51"}],
           "off_but_billed": [{"id": 2, "name": "old", "monthly_gross": "4.51"}]}
    run = fake_run({("cli-anything-hetzner", ("report", "cost")): out})
    lines = hetzner.fetch(run, "2026-12")
    assert [x.item for x in lines] == ["server:1", "server:2"]
    assert lines[0].currency == "EUR" and lines[0].amount == Decimal("4.51") and lines[0].kind == "spend"
    assert hetzner.unused(run, today=date(2026, 12, 3)) == [
        {"source": "hetzner", "item": "server:2", "name": "old", "reason": "powered off, still billed",
         "monthly": "4.51", "currency": "EUR"}]


def test_porkbun_fetch_amortizes():
    out = {"domains": [
        {"domain": "a.com", "expireDate": "2027-01-10", "auto_renew": True, "renewal_cents": 1200}],
        "unknown_tld": []}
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
    ], "unknown_tld": []}
    run = fake_run({("cli-anything-porkbun", ("report", "renewals", "--days", "3660")): out})
    got = porkbun.unused(run, today=date(2026, 12, 3))
    assert got == [{"source": "porkbun", "item": "domain:soon.com",
                    "reason": "auto-renews 2027-01-02, still used?", "monthly": "1.00", "currency": "USD"}]


# ── config / snapshots / reports ─────────────────────────────────────

from cli_anything.devfinance.core.config import Config  # noqa: E402
from cli_anything.devfinance.core.reports import burn, month_report, runway, to_base  # noqa: E402
from cli_anything.devfinance.core.coverage import collect, gaps, records  # noqa: E402
from cli_anything.devfinance.core.snapshots import latest_per_month, load_all, save  # noqa: E402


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


OK = {"status": "ok", "error": None, "lines": 1}


def test_coverage_records_every_snapshot_version():
    v3 = {"sources": {"stripe": OK, "porkbun": {"status": "partial", "error": "no price for b.zz"}}}
    assert records(v3)["porkbun"]["status"] == "partial"
    v2 = {"sources": ["stripe", "hetzner"], "errors": {"hetzner": "no token"}}
    assert records(v2) == {"stripe": {"status": "ok", "error": None},
                           "hetzner": {"status": "failed", "error": "no token"}}
    v1 = {"lines": [{"source": "stripe"}], "errors": {"porkbun": "down"}}
    assert set(records(v1)) == {"stripe", "porkbun"}


def test_gaps_is_the_one_completeness_rule():
    snap = {"sources": {"stripe": OK, "porkbun": {"status": "partial", "error": "no price for b.zz"},
                        "hetzner": {"status": "not_pulled", "error": "left out by --source"}}}
    g = gaps(snap, ["stripe", "porkbun", "hetzner", "aws"])
    assert set(g) == {"porkbun", "hetzner", "aws"}
    assert "b.zz" in g["porkbun"] and "enabled after" in g["aws"]
    assert gaps({"sources": {"stripe": OK}}, ["stripe"]) == {}


def test_collect_boundary():
    def bad_shape():
        return {}["mrr"]  # sibling output changed: KeyError

    r = collect("stripe", bad_shape)
    assert r.status == "failed" and "unexpected output from stripe: KeyError" in r.error
    r = collect("stripe", lambda: (_ for _ in ()).throw(SourceError("x", "down")))
    assert r.status == "failed" and "down" in r.error

    def our_bug():
        return undefined_name  # noqa: F821

    with pytest.raises(NameError):  # a devfinance bug is not hidden as a source failure
        collect("stripe", our_bug)


def test_run_cli_launch_failure_is_source_error():
    def broken(cmd, **kw):
        raise FileNotFoundError(2, "No such file or directory: /old/venv/bin/python")

    with pytest.raises(SourceError, match="could not start"):
        run_cli("cli-anything-stripe", ["report", "mrr"], run=broken, which=lambda e: "/bin/x")


def test_snapshots_roundtrip(tmp_path):
    p = save(tmp_path, [L("stripe", "revenue", "1")],
             {"stripe": OK, "porkbun": {"status": "failed", "error": "not installed", "lines": 0}},
             datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc))
    assert p.name == "2026-12-03T10-00-00Z.json"
    save(tmp_path, [L("stripe", "revenue", "2")], {"stripe": OK}, datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc))
    save(tmp_path, [L("stripe", "revenue", "3", month="2026-11")], {"stripe": OK},
         datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc))
    snaps = load_all(tmp_path)
    assert [s["taken_at"][:10] for s in snaps] == ["2026-11-30", "2026-12-03", "2026-12-04"]
    assert snaps[1]["sources"]["porkbun"]["error"] == "not installed"
    latest = latest_per_month(snaps)
    assert list(latest) == ["2026-11", "2026-12"]
    assert latest["2026-12"]["lines"][0]["amount"] == "2"


# ── CLI (Click runner, fake sibling CLIs) ────────────────────────────

import json  # noqa: E402

from click.testing import CliRunner  # noqa: E402

from cli_anything.devfinance import devfinance_cli  # noqa: E402

STRIPE_OUT = {"mrr": {"usd": 150000},
              "by_product": [{"product": "prod_a", "name": "Pro", "project": None, "currency": "usd", "mrr": 150000}]}
HETZNER_OUT = {"currency": "EUR",
               "servers": [{"id": 1, "name": "web", "status": "running", "monthly_gross": "4.51"},
                           {"id": 2, "name": "old", "status": "off", "monthly_gross": "4.51"}],
               "off_but_billed": [{"id": 2, "name": "old", "monthly_gross": "4.51"}]}
PORKBUN_OUT = {"domains": [{"domain": "a.com", "expireDate": "2026-12-20", "auto_renew": True,
                            "renewal_cents": 1200}], "unknown_tld": []}
ALL_OUT = {
    ("cli-anything-stripe", ("report", "mrr", "--by", "product")): STRIPE_OUT,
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


def test_pull_stripe_live_passes_live_flag(monkeypatch, home):
    """A live Stripe key is refused without --live, reads included: stripe_live opts in."""
    write_config(home, sources=["stripe"], stripe_live=True)
    use(monkeypatch, {("cli-anything-stripe", ("--live", "report", "mrr", "--by", "product")): STRIPE_OUT})
    out = json.loads(cli("pull").output)
    assert out["sources"]["stripe"]["status"] == "ok"
    write_config(home, sources=["stripe"])
    use(monkeypatch, {("cli-anything-stripe", ("report", "mrr", "--by", "product")): STRIPE_OUT})
    assert json.loads(cli("pull").output)["sources"]["stripe"]["status"] == "ok"


@pytest.mark.parametrize("v", ["yes", 1, None])
def test_stripe_live_must_be_bool(tmp_path, v):
    (tmp_path / "config.json").write_text(json.dumps({"stripe_live": v}))
    with pytest.raises(ValueError, match="stripe_live"):
        Config.load(tmp_path / "config.json")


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


REQUIRED = {  # source → (exe, args, every field its adapter reads)
    "stripe": (("cli-anything-stripe", ("report", "mrr", "--by", "product")), ["by_product"]),
    "hetzner": (("cli-anything-hetzner", ("report", "cost")), ["currency", "servers", "off_but_billed"]),
    "porkbun": (("cli-anything-porkbun", ("report", "renewals", "--days", "3660")), ["domains", "unknown_tld"]),
}
BROKEN = [(src, field, how) for src, (_, fields) in REQUIRED.items() for field in fields
          for how in ("missing", "null", "wrong_type")]


@pytest.mark.parametrize("src,field,how", BROKEN)
def test_sibling_reply_missing_field_fails_source_not_zero(monkeypatch, home, src, field, how):
    route, _ = REQUIRED[src]
    reply = dict(ALL_OUT[route])
    if how == "missing":
        del reply[field]
    else:
        reply[field] = None if how == "null" else 7
    use(monkeypatch, {**ALL_OUT, route: reply})
    out = json.loads(cli("pull").output)
    if field == "off_but_billed":  # read by `find unused`, not by pull
        r = json.loads(cli("find", "unused").output)
        assert src in r["errors"], r
        return
    assert out["sources"][src]["status"] == "failed", out["sources"][src]
    assert field in out["sources"][src]["error"]
    assert all(st["status"] == "ok" for name, st in out["sources"].items() if name != src)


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
    use(monkeypatch, {**ALL_OUT, ("cli-anything-stripe", ("report", "mrr", "--by", "product")): {"mrr": {}, "by_product": []}})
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


class FakeFirefly:
    """In-memory Firefly behind `cli-anything-firefly-iii`: accounts get,
    transactions list (paged), create, update."""

    def __init__(self, currency="USD", page_size=500):
        self.currency, self.page_size = currency, page_size
        self.groups = []   # {"id", "description", "amount", "source_id", "tags"}
        self.writes = []
        self.fail_create = None

    def add(self, description, amount, tags=("cli-anything-devfinance",), source_id="3"):
        self.groups.append({"id": str(len(self.groups) + 1), "description": description,
                            "amount": amount, "source_id": source_id, "tags": list(tags)})

    def __call__(self, args):
        opt = dict(zip(args[2::2], args[3::2]))
        if args[:2] == ["accounts", "get"]:
            return {"data": {"id": opt["--id"], "attributes": {"currency_code": self.currency}}}
        if args[:2] == ["transactions", "list"]:
            page, size = int(opt["--page"]), self.page_size
            rows = [g for g in self.groups if g["source_id"] == opt["--source-account"]]
            chunk = rows[(page - 1) * size: page * size]
            return {"data": [{"id": g["id"], "attributes": {"transactions": [
                        {"description": g["description"], "amount": g["amount"] + "0000000",
                         "source_id": g["source_id"], "type": "withdrawal", "tags": g["tags"]}]}}
                             for g in chunk],
                    "meta": {"pagination": {"total_pages": max(1, -(-len(rows) // size))}}}
        self.writes.append(args)
        if args[:2] == ["transactions", "create"]:
            if self.fail_create:
                raise SourceError(FF, self.fail_create)
            self.add(opt["--description"], opt["--amount"], tags=opt["--tags"].split(","),
                     source_id=opt["--source-account"])
            return {"data": {"id": self.groups[-1]["id"]}}
        if args[:2] == ["transactions", "update"]:
            g = next(g for g in self.groups if g["id"] == opt["--id"])
            g["amount"] = opt["--amount"]
            return {"data": {"id": g["id"]}}
        raise AssertionError(args)


def with_firefly(monkeypatch, ff, outputs=None):
    run = fake_run(outputs or ALL_OUT)
    monkeypatch.setattr(devfinance_cli, "_run", lambda exe, args: ff(list(args)) if exe == FF else run(exe, args))
    return run


def sync(*args):
    return cli("ledger", "sync", "--firefly-account", "3", *args)


def test_ledger_sync_dry_run_is_read_only_and_needs_yes(monkeypatch, home):
    ff = FakeFirefly("USD")
    with_firefly(monkeypatch, ff)
    cli("pull")
    out = json.loads(sync("--dry-run").output)
    assert out["dry_run"] is True and [p["description"] for p in out["create"]] == ["porkbun domain:a.com 2026-12"]
    assert out["account_currency"] == "USD" and out["currency_ok"] is True and out["complete"] is True
    r = sync()
    assert r.exit_code == 1 and "--yes" in r.output
    assert ff.writes == []


def test_ledger_sync_currency_filter(monkeypatch, home):
    with_firefly(monkeypatch, FakeFirefly("EUR"))
    cli("pull")
    out = json.loads(sync("--currency", "EUR", "--dry-run").output)
    assert len(out["create"]) == 2 and {p["amount"] for p in out["create"]} == {"4.51"}


def test_ledger_sync_refuses_account_currency_mismatch(monkeypatch, home):
    ff = FakeFirefly("USD")
    with_firefly(monkeypatch, ff)
    cli("pull")
    assert json.loads(sync("--currency", "EUR", "--dry-run").output)["currency_ok"] is False
    r = sync("--currency", "EUR", "--yes")
    assert r.exit_code == 1 and "in USD, lines are EUR" in json.loads(r.output)["error"]
    assert ff.writes == []


def test_ledger_sync_refuses_partial_snapshot(monkeypatch, home):
    outputs = dict(ALL_OUT)
    outputs[("cli-anything-porkbun", ("report", "renewals", "--days", "3660"))] = SourceError("p", "down")
    ff = FakeFirefly("EUR")
    with_firefly(monkeypatch, ff, outputs)
    cli("pull")
    dry = json.loads(sync("--currency", "EUR", "--dry-run").output)
    assert dry["complete"] is False and "porkbun" in dry["source_errors"]
    r = sync("--currency", "EUR", "--yes")
    assert r.exit_code == 1 and "porkbun" in r.output and "--allow-partial" in r.output
    assert ff.writes == []
    out = json.loads(sync("--currency", "EUR", "--yes", "--allow-partial").output)
    assert out["created"] == 2 and out["complete"] is False


def test_ledger_sync_creates_then_rerun_is_unchanged_without_local_log(monkeypatch, home):
    ff = FakeFirefly("EUR")
    with_firefly(monkeypatch, ff)
    cli("pull")
    out = json.loads(sync("--currency", "EUR", "--yes").output)
    assert out["created"] == 2 and out["failed"] == []
    assert ff.writes[0] == ["transactions", "create", "--source-account", "3", "--type", "withdrawal",
                            "--date", "2026-12-01", "--description", "hetzner server:1 2026-12",
                            "--amount", "4.51", "--category", "devfinance:hetzner",
                            "--tags", "cli-anything-devfinance,hetzner", "--notes", "estimate"]
    (home / "audit.jsonl").unlink()  # another machine: Firefly itself says what's booked
    out = json.loads(sync("--currency", "EUR", "--yes").output)
    assert out["created"] == 0 and out["updated"] == 0 and out["unchanged"] == 2 and len(ff.writes) == 2


def test_ledger_sync_updates_changed_estimate(monkeypatch, home):
    write_config(home, sources=["porkbun"])
    ff = FakeFirefly("USD")
    ff.add("porkbun domain:a.com 2026-12", "1.00")
    moved = {("cli-anything-porkbun", ("report", "renewals", "--days", "3660")):
             {"domains": [{**PORKBUN_OUT["domains"][0], "renewal_cents": 2400}], "unknown_tld": []}}
    with_firefly(monkeypatch, ff, moved)
    cli("pull")
    dry = json.loads(sync("--dry-run").output)
    assert dry["create"] == [] and dry["update"][0]["booked"].startswith("1.00") and dry["update"][0]["amount"] == "2.00"
    out = json.loads(sync("--yes").output)
    assert out["updated"] == 1 and out["created"] == 0
    assert ff.writes == [["transactions", "update", "--id", "1", "--amount", "2.00"]]
    assert ff.groups[0]["amount"] == "2.00"


def test_ledger_sync_conflict_and_orphan_left_alone(monkeypatch, home):
    write_config(home, sources=["porkbun"])
    ff = FakeFirefly("USD")
    ff.add("porkbun domain:a.com 2026-12", "1.00")
    ff.add("porkbun domain:a.com 2026-12", "1.00")       # booked twice by hand
    ff.add("porkbun domain:gone.com 2026-12", "2.00")    # not in the snapshot any more
    ff.add("rent 2026-12", "900.00", tags=())            # not ours
    with_firefly(monkeypatch, ff)
    cli("pull")
    out = json.loads(sync("--yes").output)
    assert out["conflicts"] == [{"description": "porkbun domain:a.com 2026-12", "ids": ["1", "2"], "now": "1.00"}]
    assert out["orphans"] == [{"description": "porkbun domain:gone.com 2026-12", "ids": ["3"]}]
    assert ff.writes == []


def test_ledger_sync_reads_every_page(monkeypatch, home):
    write_config(home, sources=["porkbun"])
    ff = FakeFirefly("USD", page_size=1)
    ff.add("other 2026-12", "5.00", tags=())
    ff.add("porkbun domain:a.com 2026-12", "1.00")       # on page 2
    with_firefly(monkeypatch, ff)
    cli("pull")
    out = json.loads(sync("--yes").output)
    assert out["created"] == 0 and out["unchanged"] == 1


def test_ledger_sync_duplicate_counted_failure_exit_1(monkeypatch, home):
    ff = FakeFirefly("USD")
    ff.fail_create = "Request parameter error: Duplicate of transaction #9."
    with_firefly(monkeypatch, ff)
    cli("pull")
    out = json.loads(sync("--yes").output)
    assert out["skipped_duplicate"] == 1 and out["failed"] == []
    ff.fail_create = "Request failed: 500"
    r = sync("--yes")
    assert r.exit_code == 1 and "500" in json.loads(r.output)["failed"][0]["error"]
    log = [json.loads(x) for x in (home / "audit.jsonl").read_text().splitlines()]
    assert [e["result"] for e in log] == ["duplicate", "failed"]


def test_ledger_sync_unreadable_firefly_list_writes_nothing(monkeypatch, home):
    ff = FakeFirefly("USD")
    real = ff.__call__
    ff_calls = lambda args: {"data": [{"attributes": {"transactions": [{}]}}]} \
        if args[:2] == ["transactions", "list"] else real(args)  # noqa: E731
    run = fake_run(ALL_OUT)
    monkeypatch.setattr(devfinance_cli, "_run", lambda exe, a: ff_calls(list(a)) if exe == FF else run(exe, a))
    cli("pull")
    r = sync("--yes")
    assert r.exit_code == 1 and "unexpected transactions list output" in r.output
    assert ff.writes == []


def test_ledger_sync_firefly_not_configured(monkeypatch, home):
    use(monkeypatch, ALL_OUT)
    cli("pull")

    def run(exe, args):
        if exe == FF:
            raise SourceError(FF, "FIREFLY_III_BASE_URL and FIREFLY_III_PAT are required")
        return ALL_OUT[(exe, tuple(args))]

    monkeypatch.setattr(devfinance_cli, "_run", run)
    r = sync("--yes")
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


def test_ledger_plan_every_combination():
    """Each description: in the snapshot or not × booked 0, 1 or 2 times × same or other
    amount × our tag or not. Rules: create only when not booked, update only a single
    booking with another amount, never touch a conflict, never write an orphan."""
    import itertools

    from cli_anything.devfinance.core.ledger import plan

    shapes = list(itertools.product([True, False], [0, 1, 2], ["1.00", "2.00"], [True, False]))
    broken = []
    for combo in itertools.product(shapes, repeat=2):
        planned, booked = [], {}
        for i, (in_snap, n, amt, ours) in enumerate(combo):
            d = f"src item:{i} 2026-12"
            if in_snap:
                planned.append({"description": d, "amount": "1.00"})
            if n:
                booked[d] = [{"id": f"{i}-{k}", "amount": amt + "000",
                              "tags": ["cli-anything-devfinance"] if ours else []} for k in range(n)]
        r = plan(planned, booked)
        written = {p["description"] for p in r["create"]} | {p["description"] for p in r["update"]}
        for p in r["create"]:
            if booked.get(p["description"]):
                broken.append(("create while booked", combo))
        for p in r["update"]:
            hits = booked.get(p["description"]) or []
            if len(hits) != 1 or Decimal(hits[0]["amount"]) == Decimal(p["amount"]):
                broken.append(("bad update", combo))
        if written & {c["description"] for c in r["conflicts"]}:
            broken.append(("wrote a conflict", combo))
        if written & {o["description"] for o in r["orphans"]}:
            broken.append(("wrote an orphan", combo))
        accounted = written | {c["description"] for c in r["conflicts"]} | {u["description"] for u in r["unchanged"]}
        if accounted != {p["description"] for p in planned}:
            broken.append(("line dropped from the plan", combo))
    assert not broken, broken[:3]


# ── codex round: rename, FX sign, rounding, per-side FX ──────────────


def test_hetzner_rename_keeps_ledger_key():
    def out(name):
        return {"currency": "EUR", "off_but_billed": [],
                "servers": [{"id": 7, "name": name, "status": "running", "monthly_gross": "4.51"}]}
    from cli_anything.devfinance.core.ledger import description
    a = hetzner.fetch(fake_run({("cli-anything-hetzner", ("report", "cost")): out("web")}), "2026-12")
    b = hetzner.fetch(fake_run({("cli-anything-hetzner", ("report", "cost")): out("web-renamed")}), "2026-12")
    assert description(a[0]) == description(b[0]) == "hetzner server:7 2026-12"


@pytest.mark.parametrize("rate", ["0", "-1.08"])
def test_config_rejects_non_positive_fx(tmp_path, rate):
    p = tmp_path / "c.json"
    p.write_text('{"fx": {"EUR": "%s"}}' % rate)
    with pytest.raises(ValueError, match="EUR"):
        Config.load(p)


def test_runway_uses_unrounded_net():
    snaps = {"2026-12": {"lines": [L("x", "spend", "0.003").to_dict()]}}
    b = burn(snaps, 1, "USD", {})
    assert b["avg_net_base"] in ("-0.00", "0.00") and Decimal(b["avg_net_exact"]) == Decimal("-0.003")
    assert runway(Decimal("100"), Decimal(b["avg_net_exact"]))["status"] == "burning"


def test_one_side_missing_fx_keeps_the_other_subtotal():
    lines = [L("stripe", "revenue", "100"), L("hetzner", "spend", "9", "EUR")]
    r = month_report(lines, "USD", {})
    assert r["revenue_base"] == "100.00" and r["spend_base"] is None and r["net_base"] is None
    b = burn({"2026-12": {"lines": [x.to_dict() for x in lines]}}, 1, "USD", {})
    assert b["avg_revenue_base"] == "100.00" and b["avg_spend_base"] is None
    assert b["avg_net_base"] is None and b["missing_fx"] == ["EUR"]


# ── 3b/3c/3d: spend sources, projects, report project ────────────────

from cli_anything.devfinance.core.config import UNASSIGNED  # noqa: E402
from cli_anything.devfinance.core.projects import index, resolve  # noqa: E402
from cli_anything.devfinance.core.reports import project_report  # noqa: E402
from cli_anything.devfinance.sources import _spend, github  # noqa: E402


def test_old_snapshot_line_without_project_loads():
    d = Line("aws", "spend", "2026-11", "service:S3", Decimal("1"), "USD", False).to_dict()
    del d["project"]
    assert Line.from_dict(d).project is None
    p = Line("aws", "spend", "2026-11", "service:S3 @app", Decimal("1"), "USD", False, "app")
    assert Line.from_dict(p.to_dict()) == p
    with pytest.raises(ValueError):
        Line("aws", "spend", "2026-11", "x", Decimal("1"), "USD", False, "")


def test_config_projects_and_github(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"projects": {"app": {"stripe": ["prod_a"], "aws": ["app", "app"]}},
                             "github": {"org": "acme"}, "sources": ["aws", "github"]}))
    c = Config.load(p)
    assert c.projects == {"app": {"stripe": ["prod_a"], "aws": ["app"]}} and c.github == {"org": "acme"}


@pytest.mark.parametrize("cfg,msg", [
    ({"projects": {"a": {"aws": ["x"]}, "b": {"aws": ["x"]}}}, "under both"),
    ({"projects": {"a": {"paypal": ["x"]}}}, "unknown source"),
    ({"projects": {"unassigned": {"aws": ["x"]}}}, "not allowed"),
    ({"projects": {"a": {"aws": "x"}}}, "list"),
    ({"projects": ["a"]}, "object"),
    ({"github": {"org": "a", "user": "b"}}, "github"),
    ({"github": {"team": "a"}}, "github"),
])
def test_config_projects_refused(tmp_path, cfg, msg):
    p = tmp_path / "c.json"
    p.write_text(json.dumps(cfg))
    with pytest.raises(ValueError, match=msg):
        Config.load(p)


def test_same_id_under_two_sources_is_fine(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"projects": {"a": {"aws": ["x"]}, "b": {"vercel": ["x"]}}}))
    assert Config.load(p).projects["b"] == {"vercel": ["x"]}


def test_default_sources_stay_opt_in(tmp_path):
    assert Config.load(tmp_path / "none.json").sources == ["stripe", "hetzner", "porkbun"]


def P(src, kind, amt, item="i", project=None, cur="USD"):
    return Line(src, kind, "2026-11", item, Decimal(amt), cur, False, project)


def test_resolve_order():
    idx = index({"mapped": {"porkbun": ["domain:a.com"], "aws": ["legacy-tag"]}})
    assert resolve(P("porkbun", "spend", "1", "domain:a.com"), idx) == "mapped"        # 1. item in map
    assert resolve(P("aws", "spend", "1", "s @legacy-tag", "legacy-tag"), idx) == "mapped"  # 1. vendor value in map
    assert resolve(P("aws", "spend", "1", "s @web", "web"), idx) == "web"               # 2. vendor value
    assert resolve(P("vercel", "spend", "1", "s @legacy-tag", "legacy-tag"), idx) == "legacy-tag"  # map is per source
    assert resolve(P("porkbun", "spend", "1", "domain:b.com"), idx) == UNASSIGNED       # 3.


SPEND_OUT = {"month": "2026-11", "currency": "USD", "complete": True, "estimate": False, "total": "3.50",
             "lines": [{"item": "service:EC2", "amount": "3.00", "project": "web"},
                       {"item": "service:S3", "amount": "0.50", "project": None}]}
AWS_ROUTE = ("cli-anything-aws-cost", ("spend", "month", "--month", "2026-11"))


def test_spend_fetch():
    lines = _spend.fetch("aws", "cli-anything-aws-cost", fake_run({AWS_ROUTE: SPEND_OUT}), "2026-11")
    assert [(x.item, x.amount, x.project, x.estimate, x.kind) for x in lines] == [
        ("service:EC2 @web", Decimal("3.00"), "web", False, "spend"),
        ("service:S3", Decimal("0.50"), None, False, "spend")]


def test_spend_fetch_unfinished_month_is_partial_with_lines():
    with pytest.raises(PartialSource, match="pull --month 2026-11") as e:
        _spend.fetch("aws", "cli-anything-aws-cost",
                     fake_run({AWS_ROUTE: {**SPEND_OUT, "complete": False, "estimate": True}}), "2026-11")
    assert [x.estimate for x in e.value.lines] == [True, True]


@pytest.mark.parametrize("change", [
    {"month": "2026-10"}, {"total": "3.49"}, {"complete": "yes"}, {"currency": None},
    {"lines": [{"item": "x", "amount": "1"}]},                         # no project field
    {"lines": [{"item": "x", "amount": "1", "project": 5}]},
    {"lines": [{"item": "x", "amount": 1.5, "project": None}]},        # float, not a decimal string
])
def test_spend_fetch_broken_reply_raises(change):
    with pytest.raises((KeyError, TypeError, ValueError, ArithmeticError)):
        _spend.fetch("aws", "cli-anything-aws-cost", fake_run({AWS_ROUTE: {**SPEND_OUT, **change}}), "2026-11")


def test_github_needs_account_and_passes_it():
    with pytest.raises(SourceError, match="github"):
        github.fetch(fake_run({}), "2026-11", {})
    route = ("cli-anything-github-billing", ("spend", "month", "--month", "2026-11", "--org", "acme"))
    run = fake_run({route: {**SPEND_OUT, "lines": [], "total": "0"}})
    assert github.fetch(run, "2026-11", {"org": "acme"}) == [] and run.calls[0][1][-2:] == ["--org", "acme"]


def test_hetzner_label_is_project():
    out = {"currency": "EUR", "servers": [
        {"id": 1, "name": "web", "status": "running", "monthly_gross": "4.51", "labels": {"project": "app"}},
        {"id": 2, "name": "x", "status": "running", "monthly_gross": "4.51", "labels": {"env": "dev"}},
        {"id": 3, "name": "old", "status": "running", "monthly_gross": "4.51"}]}
    lines = hetzner.fetch(fake_run({("cli-anything-hetzner", ("report", "cost")): out}), "2026-11")
    assert [x.project for x in lines] == ["app", None, None]
    assert [x.item for x in lines] == ["server:1", "server:2", "server:3"]  # ledger key unchanged


def test_project_report_sums_to_month_report_and_per_side_fx():
    lines = [P("stripe", "revenue", "100", "product:a", "app"), P("aws", "spend", "30", "s @app", "app"),
             P("hetzner", "spend", "10", "server:1", None, "EUR"), P("porkbun", "spend", "1", "domain:a.com"),
             P("stripe", "revenue", "50", "product:b", None, "GBP")]
    projects = {"app": {"porkbun": ["domain:a.com"]}, "empty": {"aws": ["nothing"]}}
    fx = {"EUR": Decimal("1.10")}  # GBP missing
    r = project_report(lines, "USD", fx, projects)
    assert set(r["projects"]) == {"app", "empty", UNASSIGNED}
    assert r["projects"]["app"] == {"revenue_base": "100.00", "spend_base": "31.00", "net_base": "69.00", "lines": 3}
    assert r["projects"][UNASSIGNED] == {"revenue_base": None, "spend_base": "11.00", "net_base": None, "lines": 2}
    assert r["projects"]["empty"]["net_base"] == "0.00" and r["missing_fx"] == ["GBP"]
    full = month_report(lines, "USD", {**fx, "GBP": Decimal("1.25")})
    rp = project_report(lines, "USD", {**fx, "GBP": Decimal("1.25")}, projects)
    for side in ("revenue_base", "spend_base", "net_base"):
        assert sum(Decimal(p[side]) for p in rp["projects"].values()) == Decimal(full[side])


def test_cli_pull_new_sources_and_report_project(monkeypatch, home):
    write_config(home, sources=["stripe", "aws", "github", "vercel", "openai"], github={"user": "me"},
                 projects={"app": {"stripe": ["product:prod_a"]}})
    month = "2026-12"
    def spend(lines, complete=False):
        total = sum(Decimal(x["amount"]) for x in lines)
        return {"month": month, "currency": "USD", "complete": complete, "estimate": not complete,
                "total": str(total), "lines": lines}
    outputs = {
        ("cli-anything-stripe", ("report", "mrr", "--by", "product")): STRIPE_OUT,
        ("cli-anything-aws-cost", ("spend", "month", "--month", month)):
            spend([{"item": "service:EC2", "amount": "20.00", "project": "app"}]),
        ("cli-anything-github-billing", ("spend", "month", "--month", month, "--user", "me")):
            spend([{"item": "sku:actions/linux", "amount": "4.00", "project": "me/app"}]),
        ("cli-anything-vercel", ("spend", "month", "--month", month)):
            spend([{"item": "sku:pro", "amount": "20", "project": None}]),
        ("cli-anything-openai-billing", ("spend", "month", "--month", month)):
            SourceError("cli-anything-openai-billing", "OpenAI HTTP 401"),
    }
    use(monkeypatch, outputs)
    pulled = json.loads(cli("pull").output)
    assert pulled["by_source"] == {"stripe": 1, "aws": 1, "github": 1, "vercel": 1}
    assert pulled["sources"]["openai"]["status"] == "failed"
    out = json.loads(cli("report", "project").output)
    assert out["projects"]["app"] == {"revenue_base": "1500.00", "spend_base": "20.00", "net_base": "1480.00",
                                      "lines": 2}
    assert out["projects"]["me/app"]["spend_base"] == "4.00"
    assert out["projects"][UNASSIGNED]["spend_base"] == "20.00"
    assert out["complete"] is False and "openai" in out["source_errors"]
    month_out = json.loads(cli("report", "month").output)
    assert month_out["spend_base"] == "44.00"


def test_project_report_unassigned_always_present():
    r = project_report([P("aws", "spend", "5", "s @web", "web")], "USD", {}, {})
    assert r["projects"][UNASSIGNED] == {"revenue_base": "0.00", "spend_base": "0.00", "net_base": "0.00",
                                         "lines": 0}


@pytest.mark.parametrize("text", ["null", "[]", "3", '"x"'])
def test_non_object_config_is_value_error(tmp_path, text):
    (tmp_path / "config.json").write_text(text)
    with pytest.raises(ValueError, match="JSON object"):
        Config.load(tmp_path / "config.json")


def _spend_reply(month, amount, complete):
    return {"month": month, "currency": "USD", "complete": complete, "estimate": not complete,
            "total": amount, "lines": [{"item": "service:EC2", "amount": amount, "project": None}]}


def test_unfinished_billed_month_left_out_of_burn_until_settled(monkeypatch, home):
    """Codex #795 P1: an unfinished billed month must not count as a full month."""
    write_config(home, sources=["stripe", "aws"])
    aws_nov = ("cli-anything-aws-cost", ("spend", "month", "--month", "2026-11"))
    stripe = ("cli-anything-stripe", ("report", "mrr", "--by", "product"))
    use(monkeypatch, {stripe: STRIPE_OUT, aws_nov: _spend_reply("2026-11", "5.00", False)})
    monkeypatch.setattr(devfinance_cli, "_now", lambda: NOW.replace(month=11))
    assert json.loads(cli("pull").output)["sources"]["aws"]["status"] == "partial"
    monkeypatch.setattr(devfinance_cli, "_now", lambda: NOW)
    b = json.loads(cli("report", "burn", "--months", "1").output)
    assert b["months_used"] == [] and "aws" in b["incomplete_months"]["2026-11"][0]
    run = use(monkeypatch, {aws_nov: _spend_reply("2026-11", "80.00", True)})
    out = json.loads(cli("pull", "--month", "2026-11").output)
    assert out["refetched"] == ["aws"] and out["errors"] == {} and [c[0] for c in run.calls] == ["cli-anything-aws-cost"]
    b = json.loads(cli("report", "burn", "--months", "1").output)
    assert b["months_used"] == ["2026-11"] and b["avg_spend_base"] == "80.00"
    assert b["estimate"] is True  # stripe MRR is still list price
    nov = json.loads(cli("report", "month", "--month", "2026-11").output)
    assert nov["complete"] is True and nov["revenue_base"] == "1500.00"  # stripe kept from November


@pytest.mark.parametrize("args,msg", [
    (["--month", "2026-12"], "only a past month"), (["--month", "2026-1"], "YYYY-MM"),
    (["--month", "2026-10"], "No snapshot for 2026-10"),
    (["--month", "2026-11", "--source", "stripe"], "No billed source"),
])
def test_pull_month_refused(monkeypatch, home, args, msg):
    write_config(home, sources=["stripe", "aws"])
    run = use(monkeypatch, {})
    r = cli("pull", *args)
    assert r.exit_code == 1 and msg in json.loads(r.output)["error"] and not run.calls


def test_burn_estimate_false_when_only_billed_final_lines(monkeypatch, home):
    """Codex #795 P2: burn says whether its months hold estimates."""
    write_config(home, sources=["aws"])
    use(monkeypatch, {("cli-anything-aws-cost", ("spend", "month", "--month", "2026-12")):
                      _spend_reply("2026-12", "9.00", True)})
    cli("pull")
    assert json.loads(cli("report", "burn", "--months", "1").output)["estimate"] is False
