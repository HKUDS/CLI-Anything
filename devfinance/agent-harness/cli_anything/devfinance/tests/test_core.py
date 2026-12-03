"""Unit tests for cli-anything-devfinance. No network, no sibling CLIs needed."""

import subprocess
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from cli_anything.devfinance.core.model import Line
from cli_anything.devfinance.core.money import d2, minor_to_decimal
from cli_anything.devfinance.core.runner import SourceError, run_cli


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


def test_minor_to_decimal():
    assert minor_to_decimal(150000, "usd") == Decimal("1500")
    assert str(minor_to_decimal(150000, "usd")) == "1500.00"
    assert minor_to_decimal(50000, "VND") == Decimal("50000")
    assert minor_to_decimal(1500, "kwd") == Decimal("1.5")


def _proc(code, stdout="", stderr=""):
    return lambda cmd, **kw: subprocess.CompletedProcess(cmd, code, stdout=stdout, stderr=stderr)


def test_run_cli_missing_exe():
    with pytest.raises(SourceError, match="pip install"):
        run_cli("cli-anything-stripe", ["report", "mrr"], which=lambda e: None)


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


def test_porkbun_fetch_amortizes_and_skips_unknown_price():
    out = {"domains": [
        {"domain": "a.com", "expireDate": "2027-01-10", "auto_renew": True, "renewal_cents": 1200},
        {"domain": "b.zz", "expireDate": "2027-02-01", "auto_renew": True, "renewal_cents": None}]}
    run = fake_run({("cli-anything-porkbun", ("report", "renewals", "--days", "365")): out})
    lines = porkbun.fetch(run, "2026-12")
    assert len(lines) == 1
    assert lines[0].amount == Decimal("1.00") and lines[0].currency == "USD" and lines[0].item == "domain:a.com"


def test_porkbun_unused_window():
    out = {"domains": [
        {"domain": "soon.com", "expireDate": "2027-01-02", "auto_renew": True, "renewal_cents": 1200},
        {"domain": "later.com", "expireDate": "2027-03-03", "auto_renew": True, "renewal_cents": 1200},
        {"domain": "manual.com", "expireDate": "2027-01-02", "auto_renew": False, "renewal_cents": 1200},
    ]}
    run = fake_run({("cli-anything-porkbun", ("report", "renewals", "--days", "365")): out})
    got = porkbun.unused(run, today=date(2026, 12, 3))
    assert got == [{"source": "porkbun", "item": "domain:soon.com",
                    "reason": "auto-renews 2027-01-02, still used?", "monthly": "1.00", "currency": "USD"}]
