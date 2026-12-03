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
