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
