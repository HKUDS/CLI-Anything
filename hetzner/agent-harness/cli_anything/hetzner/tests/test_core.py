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


def test_2xx_without_json_is_an_error_not_empty():
    # The call may have worked: never read an unreadable 2xx as "{}".
    s = FakeSession([FakeResp(201, None)])
    with pytest.raises(HetznerError) as e:
        HetznerClient("tok", session=s).request("POST", "/servers", body={})
    assert e.value.code == "bad_response"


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


@pytest.mark.parametrize("body", [
    {"meta": {"pagination": {"next_page": None}}},                       # no list
    {"servers": None, "meta": {"pagination": {"next_page": None}}},      # null list
    {"servers": [{"id": i} for i in range(50)]},                         # full page, no paging
])
def test_list_all_refuses_incomplete_pages(body):
    s = FakeSession([FakeResp(200, body)])
    with pytest.raises(HetznerError, match="Refusing"):
        HetznerClient("tok", session=s).list_all("/servers", "servers")


def test_list_all_short_page_without_paging_is_complete():
    s = FakeSession([FakeResp(200, {"locations": [{"id": 1}]})])
    assert HetznerClient("tok", session=s).list_all("/locations", "locations") == [{"id": 1}]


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


# Primary IPv4: 0.50 net / 0.60 gross per month in nbg1 (test numbers, not real prices).
PRICING = {"pricing": {"currency": "EUR", "vat_rate": "19.00", "primary_ips": [
    {"type": "ipv4", "prices": [{"location": "nbg1",
                                 "price_hourly": {"net": "0.0008", "gross": "0.0010"},
                                 "price_monthly": {"net": "0.5000000000", "gross": "0.6000000000"}}]},
    {"type": "ipv6", "prices": [{"location": "nbg1",
                                 "price_hourly": {"net": "0", "gross": "0"},
                                 "price_monthly": {"net": "0", "gross": "0"}}]}]}}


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
    r = fleet_cost([server(1, "a"), server(2, "b", status="off", monthly="10.00")], PRICING["pricing"])
    # types 4.51 + 10.00, plus 0.60 IPv4 each
    assert r["total_monthly_gross"] == Decimal("15.71")
    assert r["total_monthly_net"] == Decimal("8.58")
    assert r["servers"][1] == {"id": 2, "name": "b", "status": "off", "type": "cx22",
                               "location": "nbg1", "ipv4": "1.2.3.4",
                               "monthly_gross": Decimal("10.60"), "ipv4_monthly_gross": Decimal("0.60"),
                               "labels": {}}


def test_fleet_cost_server_without_ipv4():
    srv = {**server(1, "a"), "public_net": {"ipv4": None, "ipv6": {"ip": "2001:db8::/64"}}}
    r = fleet_cost([srv], PRICING["pricing"])
    assert r["total_monthly_gross"] == Decimal("4.51") and r["servers"][0]["ipv4"] is None


def test_ipv4_price_missing_location_refuses():
    from cli_anything.hetzner.core.pricing import ipv4_price

    assert ipv4_price(PRICING["pricing"], "nbg1")["monthly_gross"] == Decimal("0.60")
    with pytest.raises(ValueError, match="IPv4"):
        ipv4_price(PRICING["pricing"], "hel1")
    with pytest.raises(ValueError, match="IPv4"):
        fleet_cost([server(1, "a")], {"currency": "EUR"})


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


@pytest.mark.parametrize("bad", ['"Infinity"', '"-Infinity"', '"NaN"', '"-5"', '"abc"'])
def test_budget_load_rejects_non_finite_or_negative(tmp_path, bad):
    p = tmp_path / "c.json"
    p.write_text('{"max_server_monthly": "10", "monthly_budget": %s}' % bad)
    with pytest.raises(ValueError, match="monthly_budget"):
        Budget.load(p)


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


# ── CLI (Click runner, fake client) ──────────────────────────────────

import json  # noqa: E402

from click.testing import CliRunner  # noqa: E402

from cli_anything.hetzner import hetzner_cli  # noqa: E402



class FakeClient:
    """Routes (method, path) -> response. Lists keyed by ("LIST", path)."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def _hit(self, key):
        r = self.routes[key]
        if isinstance(r, Exception):
            raise r
        return r

    def request(self, method, path, params=None, body=None):
        self.calls.append((method, path, params, body))
        return self._hit((method, path))

    def list_all(self, path, key, params=None):
        self.calls.append(("LIST", path, params, None))
        return self._hit(("LIST", path))

    def writes(self):
        return [c for c in self.calls if c[0] in ("POST", "DELETE")]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLI_ANYTHING_HETZNER_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def budget(home):
    (home / "config.json").write_text('{"max_server_monthly": "10", "monthly_budget": "20"}')


def make(monkeypatch, routes):
    client = FakeClient(routes)
    monkeypatch.setenv("HCLOUD_TOKEN", "tok")
    monkeypatch.setattr(hetzner_cli, "_client_factory", lambda tok: client)
    return client


def run(*args):
    return CliRunner().invoke(hetzner_cli.cli, ["--json", *args])


def create_routes(fleet=None, created=None):
    return {
        ("GET", "/server_types"): {"server_types": [stype()]},
        ("LIST", "/servers"): fleet if fleet is not None else [server(1, "old")],
        ("GET", "/pricing"): PRICING,
        ("POST", "/servers"): created or {
            "server": {**server(9, "web-1"), "status": "initializing"},
            "action": {"id": 1, "status": "running"},
            "root_password": None,
        },
    }


CREATE = ["server", "create", "web-1", "--type", "cx22", "--image", "ubuntu-24.04", "--location", "nbg1"]


def test_missing_token(monkeypatch, home):
    monkeypatch.delenv("HCLOUD_TOKEN", raising=False)
    r = run("server", "list")
    assert r.exit_code == 1 and "HCLOUD_TOKEN" in json.loads(r.output)["error"]


def test_create_without_budget_refused(monkeypatch, home):
    c = make(monkeypatch, create_routes())
    r = run(*CREATE, "--yes")
    assert r.exit_code == 1 and "monthly_budget" in r.output and c.writes() == []


def test_create_dry_run(monkeypatch, budget):
    c = make(monkeypatch, create_routes())
    out = json.loads(run(*CREATE, "--ssh-key", "laptop", "--label", "env=prod", "--dry-run").output)
    assert out["dry_run"] is True
    # cx22 4.51 + new primary IPv4 0.60
    assert out["monthly_gross"] == "5.11" and out["hourly_gross"] == "0.0080"
    # Hourly = server type + the primary IPv4 Hetzner creates by default.
    assert out["server_hourly_gross"] == "0.0070" and out["ipv4_hourly_gross"] == "0.0010"
    assert out["server_monthly_gross"] == "4.51" and out["ipv4_monthly_gross"] == "0.60"
    assert out["currency"] == "EUR"
    assert out["fleet_monthly_now"] == "5.11" and out["fleet_monthly_after"] == "10.22"
    assert out["body"] == {"name": "web-1", "server_type": "cx22", "image": "ubuntu-24.04",
                           "location": "nbg1", "ssh_keys": ["laptop"], "labels": {"env": "prod"}}
    assert c.writes() == []
    assert c.calls[0][2] == {"name": "cx22"}


def test_create_needs_yes(monkeypatch, budget):
    c = make(monkeypatch, create_routes())
    r = run(*CREATE)
    assert r.exit_code == 1 and "--yes" in r.output and "5.11 EUR" in r.output
    assert c.writes() == []


def test_create_over_fleet_budget(monkeypatch, budget):
    fleet = [server(i, f"s{i}") for i in range(3)]  # 15.33 now, + 5.11 = 20.44 > 20
    c = make(monkeypatch, create_routes(fleet=fleet))
    r = run(*CREATE, "--yes")
    assert r.exit_code == 1 and "monthly_budget" in r.output and c.writes() == []


def test_create_max_monthly_flag(monkeypatch, budget):
    make(monkeypatch, create_routes())
    r = run(*CREATE, "--max-monthly", "4.00", "--yes")
    assert r.exit_code == 1 and "--max-monthly" in r.output


def test_create_unknown_type(monkeypatch, budget):
    routes = create_routes()
    routes[("GET", "/server_types")] = {"server_types": []}
    make(monkeypatch, routes)
    r = run(*CREATE, "--yes")
    assert r.exit_code == 1 and "cx22" in r.output


def test_create_deprecated_type(monkeypatch, budget):
    routes = create_routes()
    routes[("GET", "/server_types")] = {"server_types": [stype(deprecation={"unavailable_after": "2026-01-01"})]}
    make(monkeypatch, routes)
    r = run(*CREATE, "--yes")
    assert r.exit_code == 1 and "deprecated" in r.output


def test_create_bad_label(monkeypatch, budget):
    make(monkeypatch, create_routes())
    r = run(*CREATE, "--label", "nokey", "--dry-run")
    assert r.exit_code == 1 and "k=v" in r.output


def test_create_success_saves_password_not_stdout(monkeypatch, budget, home):
    routes = create_routes(created={
        "server": {**server(9, "web-1"), "status": "initializing"},
        "action": {"id": 1}, "root_password": "s3cret-pw"})
    c = make(monkeypatch, routes)
    r = run(*CREATE, "--yes")
    assert r.exit_code == 0, r.output
    assert "s3cret-pw" not in r.output
    out = json.loads(r.output)
    assert out["id"] == 9 and out["ipv4"] == "1.2.3.4" and out["monthly_gross"] == "5.11"
    pw_file = home / "secrets" / "web-1.root_password"
    assert out["root_password_file"] == str(pw_file) and pw_file.read_text() == "s3cret-pw\n"
    assert c.writes()[0][3]["name"] == "web-1"
    log = (home / "audit.jsonl").read_text()
    assert "s3cret-pw" not in log
    entry = hetzner_cli.AuditLog(home / "audit.jsonl").read()[-1]
    assert entry["action"] == "server.create" and entry["ok"] is True and entry["server_id"] == 9


def test_password_saved_even_if_audit_append_fails(monkeypatch, budget, home):
    routes = create_routes(created={
        "server": {**server(9, "web-1"), "status": "initializing"},
        "action": {"id": 1}, "root_password": "s3cret-pw"})
    make(monkeypatch, routes)
    real = hetzner_cli.AuditLog.append

    def append(self, row):
        if row.get("ok"):
            raise OSError("No space left on device")
        return real(self, row)

    monkeypatch.setattr(hetzner_cli.AuditLog, "append", append)
    r = run(*CREATE, "--yes")
    assert r.exit_code == 1 and "id 9" in r.output and "audit log could not be written" in r.output
    assert (home / "secrets" / "web-1.root_password").read_text() == "s3cret-pw\n"
    assert "s3cret-pw" not in r.output


def test_fleet_type_without_location_price_uses_catalog(monkeypatch, home):
    srv = server(7, "old")
    srv["server_type"] = {**srv["server_type"], "prices": []}
    c = make(monkeypatch, {("LIST", "/servers"): [srv], ("GET", "/pricing"): PRICING,
                           ("LIST", "/server_types"): [stype()]})
    out = json.loads(run("server", "list").output)
    assert out["data"][0]["monthly_gross"] == "5.11"
    assert [x for x in c.calls if x[1] == "/server_types"]


def test_fleet_with_embedded_prices_skips_catalog(monkeypatch, home):
    c = make(monkeypatch, {("LIST", "/servers"): [server(7, "old")], ("GET", "/pricing"): PRICING})
    assert run("server", "list").exit_code == 0
    assert not [x for x in c.calls if x[1] == "/server_types"]


def test_fleet_type_priced_nowhere_is_an_error(monkeypatch, home):
    srv = server(7, "old")
    srv["server_type"] = {**srv["server_type"], "prices": []}
    make(monkeypatch, {("LIST", "/servers"): [srv], ("GET", "/pricing"): PRICING,
                       ("LIST", "/server_types"): []})
    r = run("server", "list")
    assert r.exit_code == 1 and "no price in nbg1" in r.output


def test_create_uniqueness_error_hint(monkeypatch, budget, home):
    routes = create_routes()
    routes[("POST", "/servers")] = hetzner_cli.HetznerError("name is already used", code="uniqueness_error", status=409)
    make(monkeypatch, routes)
    r = run(*CREATE, "--yes")
    assert r.exit_code == 1 and "server list" in r.output
    rows = hetzner_cli.AuditLog(home / "audit.jsonl").read()
    assert [x["outcome"] for x in rows] == ["pending", "failed"]


@pytest.mark.parametrize("err", [
    hetzner_cli.HetznerError("Could not reach Hetzner: timeout", code="network"),
    hetzner_cli.HetznerError("server error", code="server_error", status=503),
    hetzner_cli.HetznerError("no JSON", code="bad_response", status=201),
])
def test_create_unknown_outcome_logged_and_explained(monkeypatch, budget, home, err):
    routes = create_routes()
    routes[("POST", "/servers")] = err
    make(monkeypatch, routes)
    r = run(*CREATE, "--yes")
    assert r.exit_code == 1 and "may have been created" in r.output
    rows = hetzner_cli.AuditLog(home / "audit.jsonl").read()
    assert [x["outcome"] for x in rows] == ["pending", "unknown"]


def test_create_reply_without_server_id_is_unknown(monkeypatch, budget, home):
    make(monkeypatch, create_routes(created={"action": {"id": 1}}))
    r = run(*CREATE, "--yes")
    assert r.exit_code == 1 and "may have been created" in r.output
    assert hetzner_cli.AuditLog(home / "audit.jsonl").read()[-1]["outcome"] == "unknown"


def test_pricing_without_currency_refused(monkeypatch, budget, home):
    routes = create_routes()
    routes[("GET", "/pricing")] = {"pricing": {**PRICING["pricing"], "currency": None}}
    c = make(monkeypatch, routes)
    r = run(*CREATE, "--yes")
    assert r.exit_code == 1 and "no currency" in r.output and c.writes() == []


def test_create_reads_fleet_and_posts_under_lock(monkeypatch, budget, home):
    import contextlib

    events = []

    @contextlib.contextmanager
    def tracking(path):
        events.append("lock")
        yield
        events.append("unlock")

    monkeypatch.setattr(hetzner_cli, "write_lock", tracking)
    c = make(monkeypatch, create_routes())
    real = c.list_all
    c.list_all = lambda *a, **k: events.append("fleet") or real(*a, **k)
    real_req = c.request
    c.request = lambda m, p, **k: events.append(m) or real_req(m, p, **k)
    assert run(*CREATE, "--ssh-key", "me", "--yes").exit_code == 0
    assert events == ["GET", "lock", "fleet", "GET", "POST", "unlock"]


def test_delete_by_name_dry_run(monkeypatch, home):
    c = make(monkeypatch, {("LIST", "/servers"): [server(7, "old")], ("GET", "/pricing"): PRICING})
    out = json.loads(run("server", "delete", "old", "--dry-run").output)
    assert out["id"] == 7 and out["saves_monthly"] == "5.11" and c.writes() == []
    assert c.calls[0][2] == {"name": "old"}


def test_delete_needs_yes_then_deletes(monkeypatch, home):
    routes = {("GET", "/servers/7"): {"server": server(7, "old")}, ("GET", "/pricing"): PRICING,
              ("LIST", "/servers"): [],
              ("DELETE", "/servers/7"): {"action": {"id": 3, "status": "running"}}}
    c = make(monkeypatch, routes)
    r = run("server", "delete", "7")
    assert r.exit_code == 1 and "--yes" in r.output and c.writes() == []
    r = run("server", "delete", "7", "--yes")
    assert r.exit_code == 0 and c.writes() == [("DELETE", "/servers/7", None, None)]
    rows = hetzner_cli.AuditLog(home / "audit.jsonl").read()
    assert [(x["action"], x.get("outcome"), x["ok"]) for x in rows] == [
        ("server.delete", "pending", False), ("server.delete", None, True)]


def test_delete_unknown_name(monkeypatch, home):
    make(monkeypatch, {("LIST", "/servers"): []})
    r = run("server", "delete", "ghost", "--yes")
    assert r.exit_code == 1 and "ghost" in r.output


def test_server_type_list_sorted_and_filters(monkeypatch, home):
    types = [stype("big", monthly="20.00"), stype("cx22"), stype("gone", deprecation={"x": 1}),
             stype("elsewhere", loc="hel1")]
    make(monkeypatch, {("LIST", "/server_types"): types, ("GET", "/pricing"): PRICING})
    out = json.loads(run("server-type", "list", "--location", "nbg1").output)
    assert [r["name"] for r in out["data"]] == ["cx22", "big"]
    assert out["data"][0]["monthly_gross"] == "4.51" and out["currency"] == "EUR"


def test_server_list_and_label_selector(monkeypatch, home):
    c = make(monkeypatch, {("LIST", "/servers"): [server(1, "a")], ("GET", "/pricing"): PRICING})
    out = json.loads(run("server", "list", "--label-selector", "env=prod").output)
    assert out["count"] == 1 and out["data"][0]["monthly_gross"] == "5.11"
    assert c.calls[0][2] == {"label_selector": "env=prod"}


def test_report_cost(monkeypatch, budget):
    make(monkeypatch, {("LIST", "/servers"): [server(1, "a"), server(2, "b", status="off")],
                       ("GET", "/pricing"): PRICING})
    out = json.loads(run("report", "cost").output)
    assert out["total_monthly_gross"] == "10.22" and out["monthly_budget"] == "20.00"
    assert out["budget_left"] == "9.78"
    assert out["off_but_billed"] == [{"id": 2, "name": "b", "monthly_gross": "5.11"}]


def test_report_cost_rows_carry_labels(monkeypatch, budget):
    tagged = server(1, "a")
    tagged["labels"] = {"project": "myapp", "env": "prod"}
    make(monkeypatch, {("LIST", "/servers"): [tagged, server(2, "b")], ("GET", "/pricing"): PRICING})
    rows = json.loads(run("report", "cost").output)["servers"]
    assert rows[0]["labels"] == {"project": "myapp", "env": "prod"}
    assert rows[1]["labels"] == {}


def test_status(monkeypatch, home):
    make(monkeypatch, {("LIST", "/servers"): [server(1, "a")], ("GET", "/pricing"): PRICING})
    out = json.loads(run("status").output)
    assert out == {"currency": "EUR", "vat_rate": "19.00", "servers": 1,
                   "fleet_monthly_gross": "5.11", "budget_set": False}


def test_simple_lists(monkeypatch, home):
    make(monkeypatch, {("LIST", "/locations"): [{"name": "nbg1", "city": "Nuremberg", "country": "DE"}],
                       ("LIST", "/images"): [{"id": 1, "name": "ubuntu-24.04", "architecture": "x86"}],
                       ("LIST", "/ssh_keys"): [{"id": 1, "name": "laptop", "fingerprint": "aa"}]})
    assert json.loads(run("location", "list").output)["data"][0]["name"] == "nbg1"
    assert json.loads(run("image", "list").output)["data"][0]["name"] == "ubuntu-24.04"
    assert json.loads(run("ssh-key", "list").output)["data"][0]["name"] == "laptop"


def test_audit_list(monkeypatch, home):
    hetzner_cli.AuditLog(home / "audit.jsonl").append({"action": "x", "ok": True})
    assert json.loads(run("audit", "list").output)["count"] == 1


def test_create_dry_run_without_budget_shows_block(monkeypatch, home):
    c = make(monkeypatch, create_routes())
    r = run(*CREATE, "--dry-run")
    assert r.exit_code == 0
    out = json.loads(r.output)
    assert out["allowed"] is False and "monthly_budget" in out["blocked_by"]
    assert out["monthly_gross"] == "5.11" and c.writes() == []


def test_create_dry_run_allowed_flag(monkeypatch, budget):
    make(monkeypatch, create_routes())
    out = json.loads(run(*CREATE, "--dry-run").output)
    assert out["allowed"] is True and out["blocked_by"] is None


def test_delete_numeric_name_that_is_another_id_refused(monkeypatch, home):
    routes = {("LIST", "/servers"): [server(12, "7")], ("GET", "/servers/7"): {"server": server(7, "db")},
              ("GET", "/pricing"): PRICING}
    c = make(monkeypatch, routes)
    r = run("server", "delete", "7", "--yes")
    assert r.exit_code == 1 and "--id" in r.output and c.writes() == []


def test_delete_numeric_name_without_id_clash_uses_name(monkeypatch, home):
    routes = {("LIST", "/servers"): [server(12, "7")],
              ("GET", "/servers/7"): hetzner_cli.HetznerError("not found", code="not_found", status=404),
              ("GET", "/pricing"): PRICING, ("DELETE", "/servers/12"): {"action": {"id": 3}}}
    c = make(monkeypatch, routes)
    r = run("server", "delete", "7", "--yes")
    assert r.exit_code == 0, r.output
    assert c.writes() == [("DELETE", "/servers/12", None, None)]


def test_delete_by_id_flag_is_exact(monkeypatch, home):
    routes = {("GET", "/servers/7"): {"server": server(7, "db")}, ("GET", "/pricing"): PRICING,
              ("DELETE", "/servers/7"): {"action": {"id": 3}}}
    c = make(monkeypatch, routes)
    r = run("server", "delete", "--id", "7", "--yes")
    assert r.exit_code == 0, r.output
    assert ("LIST", "/servers", {"name": "7"}, None) not in c.calls
    assert c.writes() == [("DELETE", "/servers/7", None, None)]


def test_create_without_ssh_key_refused_if_password_cant_be_saved(monkeypatch, budget, home):
    (home / "secrets").write_text("not a dir")  # mkdir fails
    c = make(monkeypatch, create_routes())
    r = run(*CREATE, "--yes")
    assert r.exit_code == 1 and "root password" in r.output and c.writes() == []


def test_create_with_ssh_key_skips_password_preflight(monkeypatch, budget, home):
    (home / "secrets").write_text("not a dir")
    c = make(monkeypatch, create_routes())
    r = run(*CREATE, "--ssh-key", "me", "--yes")
    assert r.exit_code == 0, r.output
    assert len(c.writes()) == 1


def test_delete_ok_but_audit_unwritable_reports_the_delete(monkeypatch, home):
    routes = {("GET", "/servers/7"): {"server": server(7, "old")}, ("GET", "/pricing"): PRICING,
              ("LIST", "/servers"): [],
              ("DELETE", "/servers/7"): {"action": {"id": 3, "status": "running"}}}
    make(monkeypatch, routes)
    real = hetzner_cli.AuditLog.append

    def append(self, row):
        if row.get("ok"):
            raise OSError("No space left on device")
        return real(self, row)

    monkeypatch.setattr(hetzner_cli.AuditLog, "append", append)
    r = run("server", "delete", "7", "--yes")
    out = json.loads(r.output)
    assert r.exit_code == 1 and "accepted the delete" in out["error"] and "id 7" in out["error"]


def test_audit_unwritable_before_send_is_json_error(monkeypatch, home):
    c = make(monkeypatch, {("GET", "/servers/7"): {"server": server(7, "old")},
                           ("GET", "/pricing"): PRICING, ("LIST", "/servers"): []})
    monkeypatch.setattr(hetzner_cli.AuditLog, "append",
                        lambda self, row: (_ for _ in ()).throw(OSError("read-only fs")))
    r = run("server", "delete", "7", "--yes")
    assert r.exit_code == 1 and "read-only fs" in json.loads(r.output)["error"]
    assert c.writes() == []


def test_password_create_refused_on_windows(monkeypatch, tmp_path):
    from cli_anything.hetzner.core.guard import GuardError, check_secret_dir
    monkeypatch.setattr(os, "name", "nt")
    with pytest.raises(GuardError, match="--ssh-key"):
        check_secret_dir(tmp_path, "web-1")


def test_unknown_outcome_survives_unwritable_audit(monkeypatch, home):
    routes = {("GET", "/servers/7"): {"server": server(7, "old")}, ("GET", "/pricing"): PRICING,
              ("LIST", "/servers"): [],
              ("DELETE", "/servers/7"): hetzner_cli.HetznerError("timed out", code="network")}
    make(monkeypatch, routes)
    real = hetzner_cli.AuditLog.append

    def append(self, row):
        if row.get("outcome") != "pending":
            raise OSError("No space left on device")
        return real(self, row)

    monkeypatch.setattr(hetzner_cli.AuditLog, "append", append)
    out = json.loads(run("server", "delete", "7", "--yes").output)
    assert "may have gone through" in out["error"] and "id 7" in out["error"]
    assert "No space" not in out["error"]


def test_unknown_delete_says_check_server_list(monkeypatch, home):
    routes = {("GET", "/servers/7"): {"server": server(7, "old")}, ("GET", "/pricing"): PRICING,
              ("LIST", "/servers"): [],
              ("DELETE", "/servers/7"): hetzner_cli.HetznerError("Hetzner 503", code="unavailable", status=503)}
    make(monkeypatch, routes)
    r = run("server", "delete", "7", "--yes")
    assert r.exit_code == 1 and "server list" in json.loads(r.output)["error"]
    rows = hetzner_cli.AuditLog(home / "audit.jsonl").read()
    assert rows[-1]["outcome"] == "unknown"


def test_password_create_without_password_in_reply_is_an_error(monkeypatch, budget, home):
    make(monkeypatch, create_routes())  # reply has root_password: None, no --ssh-key
    r = run(*CREATE, "--yes")
    out = json.loads(r.output)
    assert r.exit_code == 1 and "id 9" in out["error"] and "no root password" in out["error"]
    assert "Reset root password" in out["error"]
    rows = hetzner_cli.AuditLog(home / "audit.jsonl").read()
    assert rows[-1]["ok"] is True and rows[-1]["server_id"] == 9  # it exists: logged as created


def test_delete_goes_ahead_when_pricing_fails(monkeypatch, home):
    routes = {("GET", "/servers/7"): {"server": server(7, "old")},
              ("GET", "/pricing"): hetzner_cli.HetznerError("Hetzner 503", code="unavailable", status=503),
              ("LIST", "/servers"): [],
              ("DELETE", "/servers/7"): {"action": {"id": 3, "status": "running"}}}
    c = make(monkeypatch, routes)
    r = run("server", "delete", "7", "--yes")
    out = json.loads(r.output)
    assert r.exit_code == 0 and out["saves_monthly"] is None and "503" in out["pricing_error"]
    assert c.writes() == [("DELETE", "/servers/7", None, None)]
    r = run("server", "delete", "7", "--dry-run")
    assert r.exit_code == 1 and "503" in json.loads(r.output)["error"]


def test_password_kept_when_reply_has_no_server_id(monkeypatch, budget, home):
    make(monkeypatch, create_routes(created={"server": {}, "root_password": "s3cret-pw"}))
    r = run(*CREATE, "--yes")
    out = json.loads(r.output)
    assert r.exit_code == 1 and "server list" in out["error"] and "s3cret-pw" not in r.output
    assert (home / "secrets" / "web-1.root_password").read_text() == "s3cret-pw\n"
    rows = hetzner_cli.AuditLog(home / "audit.jsonl").read()
    assert rows[-1]["outcome"] == "unknown" and "s3cret-pw" not in json.dumps(rows)


def test_save_secret_refuses_symlink(tmp_path):
    (tmp_path / "secrets").mkdir(mode=0o700)
    target = tmp_path / "elsewhere"
    target.write_text("")
    (tmp_path / "secrets" / "web-1.root_password").symlink_to(target)
    with pytest.raises(OSError):
        save_secret(tmp_path, "web-1", "hunter2")
    assert target.read_text() == ""


def test_save_secret_tightens_existing_file_before_writing(tmp_path, monkeypatch):
    (tmp_path / "secrets").mkdir(mode=0o700)
    old = tmp_path / "secrets" / "web-1.root_password"
    old.write_text("old\n")
    os.chmod(old, 0o644)
    modes = []
    real_fdopen = os.fdopen
    monkeypatch.setattr(os, "fdopen", lambda fd, *a, **k: modes.append(
        stat.S_IMODE(os.fstat(fd).st_mode)) or real_fdopen(fd, *a, **k))
    save_secret(tmp_path, "web-1", "hunter2")
    assert modes == [0o600] and old.read_text() == "hunter2\n"


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-1", "0"])
def test_max_monthly_flag_rejects_non_finite(monkeypatch, budget, bad):
    c = make(monkeypatch, create_routes())
    r = run(*CREATE, "--max-monthly", bad, "--yes")
    assert r.exit_code == 1 and "greater than 0" in json.loads(r.output)["error"] and c.writes() == []


@pytest.mark.parametrize("text", ["null", "[]", "3", '"x"'])
def test_non_object_config_and_audit_are_value_errors(tmp_path, text):
    from cli_anything.hetzner.core.guard import AuditLog, Budget

    (tmp_path / "config.json").write_text(text)
    with pytest.raises(ValueError, match="JSON object"):
        Budget.load(tmp_path / "config.json")
    (tmp_path / "audit.jsonl").write_text('{"ok": true}\n' + text + "\n")
    with pytest.raises(ValueError, match="JSON object"):
        AuditLog(tmp_path / "audit.jsonl").read()
