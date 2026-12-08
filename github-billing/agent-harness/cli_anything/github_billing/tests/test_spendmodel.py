"""Shared spend output rules. Same file in every #791 spend harness."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from cli_anything.github_billing.core.spendmodel import (SpendError, bounds, build, dec, month_or_now,
                                              settled)


def test_build_sums_per_item_and_project_and_total():
    rows = [("a", Decimal("1.10"), "p1", "usd"), ("a", Decimal("2.05"), "p1", "USD"),
            ("a", Decimal("0.01"), None, "USD"), ("b", Decimal("39.1603300457"), "p2", "USD")]
    out = build("2026-11", "USD", rows, complete=True)
    assert out["lines"] == [{"item": "a", "amount": "0.01", "project": None},
                            {"item": "a", "amount": "3.15", "project": "p1"},
                            {"item": "b", "amount": "39.1603300457", "project": "p2"}]
    assert out["total"] == "42.3203300457"
    assert sum(Decimal(x["amount"]) for x in out["lines"]) == Decimal(out["total"])
    assert out["complete"] is True and out["estimate"] is False


def test_build_refuses_two_currencies():
    with pytest.raises(SpendError, match="mixes currencies"):
        build("2026-11", "USD", [("a", Decimal(1), None, "USD"), ("b", Decimal(1), None, "EUR")], True)


def test_build_empty_is_zero_not_error():
    out = build("2026-11", "USD", [], complete=False)
    assert out["total"] == "0" and out["lines"] == [] and out["estimate"] is True


@pytest.mark.parametrize("bad", [None, True, 1.5, "abc", "NaN", "Infinity", [], {}])
def test_dec_refuses_non_numbers(bad):
    with pytest.raises(SpendError):
        dec(bad, "x")


def test_dec_accepts_int_str_decimal():
    assert dec(3, "x") == 3 and dec("2.50", "x") == Decimal("2.50") and dec(Decimal("1.1"), "x") == Decimal("1.1")


def test_month_or_now():
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    assert month_or_now(None, now) == "2026-12"
    assert month_or_now("2026-01", now) == "2026-01"
    for bad in ["2026-13", "2026-1", "26-01", "2026-00"]:
        with pytest.raises(ValueError):
            month_or_now(bad, now)


def test_bounds_and_settled():
    start, end = bounds("2026-12")
    assert start == datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert end == datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert not settled(end, datetime(2027, 1, 3, 23, tzinfo=timezone.utc))
    assert settled(end, datetime(2027, 1, 4, tzinfo=timezone.utc))
