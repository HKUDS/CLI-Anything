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
