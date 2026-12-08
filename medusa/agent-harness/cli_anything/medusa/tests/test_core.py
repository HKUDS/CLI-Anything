"""Unit tests with a fake HTTP session. No network, no key, no backend."""

import json
from decimal import Decimal

import pytest
from click.testing import CliRunner

from cli_anything.medusa import medusa_cli as cli_mod
from cli_anything.medusa.core import refunds
from cli_anything.medusa.core import storeguard as sg
from cli_anything.medusa.core.client import MedusaClient, MedusaError

URL = "https://api.shop.example.com"
STORE = "api.shop.example.com"
KEY = "sk_SECRET123"


class FakeResp:
    def __init__(self, status, body, headers=None):
        self.status_code = status
        self._text = body if isinstance(body, str) else json.dumps(body)
        self.headers = headers or {}

    def json(self, **kw):
        return json.loads(self._text, **kw)


class FakeSession:
    def __init__(self):
        self.replies, self.calls = [], []

    def request(self, method, url, params=None, json=None, timeout=None, headers=None, allow_redirects=True):
        self.calls.append({"method": method, "url": url, "params": params, "body": json, "headers": headers,
                           "allow_redirects": allow_redirects})
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def ok(body):
    return FakeResp(200, body)


def pay(id_, captured, refunded=0, cur="usd"):
    return {"id": id_, "amount": captured, "currency_code": cur,
            "captures": [{"id": f"capt_{id_}", "amount": captured}] if captured else [],
            "refunds": [{"id": f"ref_{id_}", "amount": refunded}] if refunded else []}


def order(payments=(), total=50):
    return {"order": {"id": "order_1", "display_id": 1, "currency_code": "usd", "total": total,
                      "items": [{"id": "ordli_1", "quantity": 2}],
                      "payment_collections": [{"id": "paycol_1", "payments": list(payments)}]}}


# ── pure ─────────────────────────────────────────────────────────────


def test_refund_plan():
    o = order([pay("pay_1", 30, 25), pay("pay_2", 20)])["order"]
    assert refunds.plan(o, Decimal("10"))["payment_id"] == "pay_2"
    assert refunds.plan(o, Decimal("5"))["payment_id"] == "pay_1"
    with pytest.raises(MedusaError, match="most: 20"):
        refunds.plan(o, Decimal("21"))


@pytest.mark.parametrize("o", [
    {**order()["order"], "payment_collections": None},
    order([{**pay("pay_1", 30), "captures": None}])["order"],
    order([{**pay("pay_1", 30), "refunds": [{"id": "ref_1", "amount": None}]}])["order"],
    order([pay("pay_1", 30, cur="eur")])["order"],
    {**order()["order"], "currency_code": None},
    None,
])
def test_refund_plan_refuses_unreadable(o):
    with pytest.raises(MedusaError):
        refunds.plan(o, Decimal("1"))


def test_left_sums_every_capture_and_refund():
    p = {**pay("pay_1", 0), "captures": [{"amount": 30}, {"amount": 20}],
         "refunds": [{"amount": 15}, {"amount": 5.5}]}
    assert refunds.plan(order([p])["order"], Decimal("29.5"))["left_on_payment"] == "29.5"
    with pytest.raises(MedusaError, match="most: 29.5"):
        refunds.plan(order([p])["order"], Decimal("29.6"))


def test_uncaptured_payment_has_nothing_to_refund():
    with pytest.raises(MedusaError):
        refunds.plan(order([pay("pay_1", 0)])["order"], Decimal("1"))


# ── client ───────────────────────────────────────────────────────────


def test_auth_header_and_paging():
    s = FakeSession()
    c = MedusaClient(URL, KEY, session=s)
    s.replies += [ok({"orders": [{"id": "a"}], "count": 2}), ok({"orders": [{"id": "b"}], "count": 2})]
    assert [o["id"] for o in c.list_all("/orders", "orders", {}, 10)] == ["a", "b"]
    assert s.calls[0]["headers"]["Authorization"] == f"Basic {KEY}" and s.calls[1]["params"]["offset"] == 1
    assert s.calls[0]["url"] == f"{URL}/admin/orders"


@pytest.mark.parametrize("reply,state", [(FakeResp(409, {"type": "not_allowed", "message": "state"}), "failed"),
                                         (FakeResp(500, {"message": "x"}), "unknown"),
                                         (FakeResp(200, "nope"), "unknown"), (OSError("x"), "unknown"),
                                         (FakeResp(308, "", {"Location": "https://api.example.com/admin"}), "failed")])
def test_write_outcomes(reply, state):
    s = FakeSession()
    s.replies.append(reply)
    with pytest.raises(sg.Outcome) as e:
        MedusaClient(URL, KEY, session=s).write("/payments/pay_1/refund", {})
    assert e.value.state == state
    assert s.calls[0]["allow_redirects"] is False


# ── CLI ──────────────────────────────────────────────────────────────


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLI_ANYTHING_MEDUSA_HOME", str(tmp_path))
    monkeypatch.setenv("MEDUSA_URL", URL)
    monkeypatch.setenv("MEDUSA_API_KEY", KEY)
    return tmp_path


@pytest.fixture
def sess(home, monkeypatch):
    s = FakeSession()
    monkeypatch.setattr(cli_mod, "_client_factory", lambda base, k: MedusaClient(base, k, session=s))
    return s


def cfg(home, stores=(STORE,), **kw):
    (home / "config.json").write_text(json.dumps({"test_stores": list(stores), **kw}))


def run(*args):
    return CliRunner().invoke(cli_mod.cli, ["--json", *args])


def rows(home):
    return sg.Audit(home / "audit.jsonl").rows()


@pytest.mark.parametrize("url,good", [("http://localhost:9000", True), ("https://api.x.com", True),
                                      ("http://api.x.com", False), ("https://api.x.com/admin", False),
                                      ("https://k@api.x.com", False), ("", False)])
def test_backend_url(sess, home, monkeypatch, url, good):
    monkeypatch.setenv("MEDUSA_URL", url)
    from urllib.parse import urlparse
    cfg(home, stores=[urlparse(url).netloc] if url else [])
    sess.replies.append(ok({"stores": [{"name": "S", "supported_currencies": [{"currency_code": "usd"}]}]}))
    r = run("status")
    assert (r.exit_code == 0) is good


def test_live_needs_live(sess, home):
    assert "--live" in json.loads(run("order", "list").output)["error"] and not sess.calls


def test_refund_body_has_idempotency_key_and_number(sess, home):
    cfg(home)
    sess.replies += [ok(order([pay("pay_1", 50)])), ok({"payment": {"id": "pay_1"}})]
    out = json.loads(run("refund", "create", "order_1", "--amount", "10.50", "--note", "late", "--yes").output)
    call = sess.calls[1]
    assert call["url"] == f"{URL}/admin/payments/pay_1/refund"
    assert call["body"] == {"amount": 10.5, "note": "late", "idempotency_key": out["key"]}
    fields = sess.calls[0]["params"]["fields"]
    assert "*payment_collections.payments.captures" in fields and "*payment_collections.payments.refunds" in fields
    assert [r["outcome"] for r in rows(home)] == ["pending", "ok"]


def test_refund_whole_amount_is_int(sess, home):
    cfg(home)
    sess.replies += [ok(order([pay("pay_1", 50)])), ok({"payment": {"id": "pay_1"}})]
    run("refund", "create", "order_1", "--amount", "10", "--yes")
    assert sess.calls[1]["body"]["amount"] == 10 and isinstance(sess.calls[1]["body"]["amount"], int)


def test_refund_dry_run_and_needs_yes(sess, home):
    cfg(home)
    sess.replies.append(ok(order([pay("pay_1", 50)])))
    out = json.loads(run("refund", "create", "order_1", "--amount", "5", "--dry-run").output)
    assert out["dry_run"] and out["payment_id"] == "pay_1" and not rows(home)
    sess.replies.append(ok(order([pay("pay_1", 50)])))
    assert run("refund", "create", "order_1", "--amount", "5").exit_code == 1 and len(sess.calls) == 2


def test_refund_timeout_blocks_until_resolved(sess, home):
    cfg(home)
    sess.replies += [ok(order([pay("pay_1", 50)])), OSError("timeout")]
    assert run("refund", "create", "order_1", "--amount", "5", "--yes").exit_code == 1
    key = rows(home)[-1]["key"]
    r = run("order", "fulfill", "order_1", "--item", "ordli_1:1", "--yes")
    assert r.exit_code == 1 and key in json.loads(r.output)["error"] and len(sess.calls) == 2


def test_daily_cap(sess, home):
    cfg(home, daily_refund_cap={"USD": "8"})
    sess.replies += [ok(order([pay("pay_1", 50)])), ok({"payment": {"id": "pay_1"}}), ok(order([pay("pay_1", 50)]))]
    assert run("refund", "create", "order_1", "--amount", "5", "--yes").exit_code == 0
    r = run("refund", "create", "order_1", "--amount", "4", "--yes")
    assert "daily_refund_cap" in json.loads(r.output)["error"] and len(sess.calls) == 3


def test_live_refund_needs_caps(sess, home):
    cfg(home, stores=[])
    sess.replies.append(ok(order([pay("pay_1", 50)])))
    assert "Live refunds need" in json.loads(run("--live", "refund", "create", "order_1", "--amount", "1",
                                                 "--yes").output)["error"]


def test_fulfill(sess, home):
    cfg(home)
    sess.replies.append(ok({"order": {"fulfillment_status": "partially_fulfilled"}}))
    out = json.loads(run("order", "fulfill", "order_1", "--item", "ordli_1:1", "--location", "sloc_1",
                         "--no-notification", "--yes").output)
    assert sess.calls[0]["body"] == {"items": [{"id": "ordli_1", "quantity": 1}], "location_id": "sloc_1",
                                     "no_notification": True}
    assert out["result"]["fulfillment_status"] == "partially_fulfilled"


@pytest.mark.parametrize("item", ["ordli_1", "ordli_1:0", "ordli_1:x", "../x:1"])
def test_fulfill_bad_item(sess, home, item):
    cfg(home)
    assert run("order", "fulfill", "order_1", "--item", item, "--yes").exit_code == 1 and not sess.calls


def test_bad_order_id(sess, home):
    cfg(home)
    assert run("order", "get", "order_1/../../x").exit_code == 1 and not sess.calls


def test_read_error_never_shows_key(sess, home):
    cfg(home)
    sess.replies.append(OSError(f"boom {KEY}"))
    out = json.loads(run("order", "list").output)
    assert KEY not in out["error"] and out["retryable"] is True


@pytest.mark.parametrize("text", ["null", "[]", "3", '"x"'])
def test_non_object_config_and_audit_refused(tmp_path, text):
    (tmp_path / "config.json").write_text(text)
    with pytest.raises(ValueError, match="JSON object"):
        sg.Config.load(tmp_path / "config.json")
    (tmp_path / "audit.jsonl").write_text('{"key": "k"}\n' + text + "\n")
    with pytest.raises(sg.GuardError, match="line 2 is unreadable"):
        sg.Audit(tmp_path / "audit.jsonl").rows()


@pytest.mark.parametrize("amount", ['"abc"', '"NaN"', '{"x": 1}'])
def test_audit_row_with_bad_amount_refused(tmp_path, amount):
    (tmp_path / "audit.jsonl").write_text('{"key": "k", "amount": ' + amount + '}\n')
    with pytest.raises(sg.GuardError, match="line 1 is unreadable"):
        sg.Audit(tmp_path / "audit.jsonl").rows()
