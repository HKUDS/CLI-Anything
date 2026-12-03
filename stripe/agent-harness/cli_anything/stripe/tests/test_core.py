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
