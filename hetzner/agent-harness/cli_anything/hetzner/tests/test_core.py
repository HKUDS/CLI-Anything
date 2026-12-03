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
