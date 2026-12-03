"""Unit tests for cli-anything-hetzner. No network, no token needed."""

import pytest

from cli_anything.hetzner.core.client import HetznerClient, HetznerError, get_token


class FakeResp:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body
        self.content = b"" if body is None else b"x"

    def json(self):
        if self._body is None:
            raise ValueError("empty")
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def page(key, items, next_page=None):
    return {key: items, "meta": {"pagination": {"page": 1, "per_page": 50, "next_page": next_page}}}


# ── client ───────────────────────────────────────────────────────────


def test_get_sends_auth_and_params():
    s = FakeSession([FakeResp(200, {"pricing": {}})])
    HetznerClient("tok", session=s).request("GET", "/pricing", params={"a": 1})
    method, url, kw = s.calls[0]
    assert (method, url) == ("GET", "https://api.hetzner.cloud/v1/pricing")
    assert kw["headers"]["Authorization"] == "Bearer tok"
    assert kw["params"] == {"a": 1} and "json" not in kw


def test_post_sends_json():
    s = FakeSession([FakeResp(201, {"server": {"id": 1}})])
    out = HetznerClient("tok", session=s).request("POST", "/servers", body={"name": "a"})
    assert out["server"]["id"] == 1 and s.calls[0][2]["json"] == {"name": "a"}


def test_empty_body_ok():
    s = FakeSession([FakeResp(204, None)])
    assert HetznerClient("tok", session=s).request("DELETE", "/x") == {}


def test_error_mapping():
    body = {"error": {"code": "uniqueness_error", "message": "server name is already used",
                      "details": {"fields": [{"name": "name"}]}}}
    s = FakeSession([FakeResp(409, body)])
    with pytest.raises(HetznerError) as e:
        HetznerClient("tok", session=s).request("POST", "/servers", body={})
    assert e.value.code == "uniqueness_error" and e.value.status == 409
    assert "already used" in str(e.value) and e.value.details["fields"][0]["name"] == "name"


def test_error_without_json():
    s = FakeSession([FakeResp(502, None)])
    with pytest.raises(HetznerError) as e:
        HetznerClient("tok", session=s).request("GET", "/x")
    assert e.value.status == 502


def test_network_error():
    import requests

    s = FakeSession([requests.ConnectionError("dns fail")])
    with pytest.raises(HetznerError) as e:
        HetznerClient("tok", session=s).request("GET", "/x")
    assert e.value.code == "network"


def test_list_all_follows_next_page():
    s = FakeSession([
        FakeResp(200, page("servers", [{"id": 1}], next_page=2)),
        FakeResp(200, page("servers", [{"id": 2}])),
    ])
    rows = HetznerClient("tok", session=s).list_all("/servers", "servers", {"label_selector": "a=b"})
    assert [r["id"] for r in rows] == [1, 2]
    assert s.calls[0][2]["params"] == {"label_selector": "a=b", "per_page": 50, "page": 1}
    assert s.calls[1][2]["params"]["page"] == 2


def test_get_token(monkeypatch):
    monkeypatch.delenv("HCLOUD_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="HCLOUD_TOKEN"):
        get_token()
    monkeypatch.setenv("HCLOUD_TOKEN", " t ")
    assert get_token() == "t"


# ── pricing ──────────────────────────────────────────────────────────

import os  # noqa: E402
import stat  # noqa: E402
from decimal import Decimal  # noqa: E402

from cli_anything.hetzner.core.pricing import fleet_cost, fmt, type_price  # noqa: E402


def stype(name="cx22", monthly="4.5100000000", hourly="0.0070000000", loc="nbg1", deprecation=None):
    return {"name": name, "cores": 2, "memory": 4, "disk": 40, "architecture": "x86",
            "deprecation": deprecation,
            "prices": [{"location": loc,
                        "price_hourly": {"net": "0.0059", "gross": hourly},
                        "price_monthly": {"net": "3.7900000000", "gross": monthly}}]}


def server(sid, name, loc="nbg1", status="running", monthly="4.5100000000"):
    return {"id": sid, "name": name, "status": status, "server_type": stype(monthly=monthly, loc=loc),
            "location": {"name": loc}, "public_net": {"ipv4": {"ip": "1.2.3.4"}}}


def test_fmt():
    assert fmt(Decimal("4.5100000000"), "EUR") == "4.51 EUR"
    assert fmt(Decimal("0.0070000000"), "EUR", places=4) == "0.0070 EUR"


def test_type_price():
    p = type_price(stype(), "nbg1")
    assert p["monthly_gross"] == Decimal("4.51") and p["hourly_gross"] == Decimal("0.007")
    assert p["monthly_net"] == Decimal("3.79")


def test_type_price_missing_location():
    with pytest.raises(ValueError, match="nbg1"):
        type_price(stype(), "hel1")


def test_fleet_cost():
    r = fleet_cost([server(1, "a"), server(2, "b", status="off", monthly="10.00")])
    assert r["total_monthly_gross"] == Decimal("14.51")
    assert r["total_monthly_net"] == Decimal("7.58")
    assert r["servers"][1] == {"id": 2, "name": "b", "status": "off", "type": "cx22",
                               "location": "nbg1", "ipv4": "1.2.3.4",
                               "monthly_gross": Decimal("10.00")}


# ── guard ────────────────────────────────────────────────────────────

from cli_anything.hetzner.core.guard import (  # noqa: E402
    AuditLog,
    Budget,
    GuardError,
    check_create,
    save_secret,
)


def test_budget_load(tmp_path):
    assert Budget.load(tmp_path / "x.json") == Budget(None, None)
    p = tmp_path / "c.json"
    p.write_text('{"max_server_monthly": "10.00", "monthly_budget": "50"}')
    assert Budget.load(p) == Budget(Decimal("10.00"), Decimal("50"))


def test_check_create_requires_budget():
    with pytest.raises(GuardError, match="monthly_budget"):
        check_create(Budget(None, None), Decimal("4.51"), Decimal("0"), None)
    with pytest.raises(GuardError):
        check_create(Budget(Decimal("10"), None), Decimal("4.51"), Decimal("0"), None)


def test_check_create_limits():
    b = Budget(Decimal("5"), Decimal("20"))
    check_create(b, Decimal("4.51"), Decimal("15.49"), None)
    with pytest.raises(GuardError, match="max_server_monthly"):
        check_create(b, Decimal("5.01"), Decimal("0"), None)
    with pytest.raises(GuardError, match="monthly_budget"):
        check_create(b, Decimal("4.51"), Decimal("15.50"), None)
    with pytest.raises(GuardError, match="--max-monthly"):
        check_create(b, Decimal("4.51"), Decimal("0"), Decimal("4.00"))


def test_audit_log(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    log.append({"action": "server.create", "ok": True})
    assert log.read()[0]["action"] == "server.create" and "ts" in log.read()[0]
    assert log.read(limit=1) == log.read()


def test_save_secret(tmp_path):
    path = save_secret(tmp_path, "web-1", "hunter2")
    assert path.read_text() == "hunter2\n"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700
    with pytest.raises(ValueError):
        save_secret(tmp_path, "../evil", "x")
