"""Unit tests with a fake HTTP session. No network, no keys, no store."""

import json
from decimal import Decimal

import pytest
from click.testing import CliRunner

from cli_anything.woocommerce import woocommerce_cli as cli_mod
from cli_anything.woocommerce.core import refunds
from cli_anything.woocommerce.core import storeguard as sg
from cli_anything.woocommerce.core.client import WooClient, WooError

URL = "https://shop.example.com"
STORE = "shop.example.com"
KEY, SECRET = "ck_SECRET1", "cs_SECRET2"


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

    def request(self, method, url, params=None, json=None, auth=None, timeout=None, allow_redirects=True):
        self.calls.append({"method": method, "url": url, "params": params, "body": json, "auth": auth,
                           "allow_redirects": allow_redirects})
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def ok(body, headers=None):
    return FakeResp(200, body, headers)


def order(status="processing", total="50.00", refunds_=(), cur="USD"):
    return {"id": 7, "number": "7", "status": status, "currency": cur, "total": total,
            "payment_method": "stripe", "line_items": [],
            "refunds": [{"id": i, "total": t} for i, t in refunds_]}


# ── pure ─────────────────────────────────────────────────────────────


def test_refund_plan_left_after_earlier_refunds():
    p = refunds.plan(order(refunds_=[(1, "-20.00"), (2, "-5.50")]), Decimal("24.50"))
    assert p["already_refunded"] == "25.50" and p["left_after"] == "0.00" and p["currency"] == "USD"
    with pytest.raises(WooError, match="more than is left"):
        refunds.plan(order(refunds_=[(1, "-20.00")]), Decimal("30.01"))


@pytest.mark.parametrize("o", [order(status="pending"), order(status="refunded"), {**order(), "total": None},
                               {**order(), "refunds": None}, {**order(), "currency": ""},
                               order(refunds_=[(1, "abc")]), None])
def test_refund_plan_refuses_unreadable_or_wrong_state(o):
    with pytest.raises(WooError):
        refunds.plan(o, Decimal("1"))


# ── client ───────────────────────────────────────────────────────────


def test_list_all_pages_and_auth():
    s = FakeSession()
    c = WooClient(URL, KEY, SECRET, session=s)
    s.replies += [ok([{"id": 1}], {"X-WP-TotalPages": "2"}), ok([{"id": 2}], {"X-WP-TotalPages": "2"})]
    assert [x["id"] for x in c.list_all("/orders", {"status": "any"}, 500)] == [1, 2]
    assert s.calls[0]["url"] == f"{URL}/wp-json/wc/v3/orders" and s.calls[0]["auth"] == (KEY, SECRET)
    assert s.calls[1]["params"]["page"] == 2 and s.calls[0]["params"]["per_page"] == 100


def test_list_all_keeps_per_page_across_pages():
    """page=2 means rows per_page..2*per_page: a smaller per_page on page 2 would repeat rows."""
    s = FakeSession()
    c = WooClient(URL, KEY, SECRET, session=s)
    s.replies += [ok([{"id": i} for i in range(100)], {"X-WP-TotalPages": "3"}),
                  ok([{"id": i} for i in range(100, 200)], {"X-WP-TotalPages": "3"})]
    got = c.list_all("/orders", {}, 150)
    assert [x["id"] for x in got] == list(range(150))
    assert [x["params"]["per_page"] for x in s.calls] == [100, 100]


@pytest.mark.parametrize("reply,state", [
    (FakeResp(400, {"code": "woocommerce_rest_invalid", "message": "no"}), "failed"),
    (FakeResp(500, {"code": "x", "message": "gateway down"}), "unknown"),
    (FakeResp(200, "<html>"), "unknown"),
    (OSError("reset"), "unknown"),
    (FakeResp(301, "", {"Location": "https://www.shop.example.com/wp-json/wc/v3/orders/7/refunds"}), "failed"),
])
def test_write_outcomes(reply, state):
    s = FakeSession()
    s.replies.append(reply)
    with pytest.raises(sg.Outcome) as e:
        WooClient(URL, KEY, SECRET, session=s).write("POST", "/orders/7/refunds", {})
    assert e.value.state == state
    assert s.calls[0]["allow_redirects"] is False


def test_read_error_never_shows_keys():
    s = FakeSession()
    s.replies.append(OSError(f"boom {KEY} {SECRET}"))
    with pytest.raises(WooError) as e:
        WooClient(URL, KEY, SECRET, session=s).get("/orders")
    assert KEY not in str(e.value) and SECRET not in str(e.value) and e.value.retryable


# ── CLI ──────────────────────────────────────────────────────────────


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLI_ANYTHING_WOOCOMMERCE_HOME", str(tmp_path))
    monkeypatch.setenv("WOOCOMMERCE_URL", URL)
    monkeypatch.setenv("WOOCOMMERCE_KEY", KEY)
    monkeypatch.setenv("WOOCOMMERCE_SECRET", SECRET)
    return tmp_path


@pytest.fixture
def sess(home, monkeypatch):
    s = FakeSession()
    monkeypatch.setattr(cli_mod, "_client_factory", lambda base, k, sec: WooClient(base, k, sec, session=s))
    return s


def cfg(home, **kw):
    (home / "config.json").write_text(json.dumps({"test_stores": [STORE], **kw}))


def run(*args):
    return CliRunner().invoke(cli_mod.cli, ["--json", *args])


def rows(home):
    return sg.Audit(home / "audit.jsonl").rows()


@pytest.mark.parametrize("url", ["http://shop.example.com", "shop.example.com", "https://u:p@shop.example.com",
                                 "https://shop.example.com?consumer_key=x", ""])
def test_store_url_must_be_https(sess, home, monkeypatch, url):
    monkeypatch.setenv("WOOCOMMERCE_URL", url)
    cfg(home)
    r = run("status")
    assert r.exit_code == 1 and "https://" in json.loads(r.output)["error"] and not sess.calls


def test_live_store_needs_live(sess, home):
    assert "--live" in json.loads(run("order", "list").output)["error"] and not sess.calls


def test_status(sess, home):
    cfg(home)
    sess.replies.append(ok({"id": "woocommerce_currency", "value": "EUR"}))
    out = json.loads(run("status").output)
    assert out == {"store": STORE, "currency": "EUR", "mode": "test", "open_attempts": []}


def test_refund_gateway_by_default_no_restock(sess, home):
    cfg(home)
    sess.replies += [ok(order()), ok({"id": 99, "amount": "10.00", "refunded_payment": True})]
    out = json.loads(run("refund", "create", "7", "--amount", "10.00", "--reason", "late", "--yes").output)
    call = sess.calls[1]
    assert call["method"] == "POST" and call["url"].endswith("/orders/7/refunds")
    assert call["body"] == {"amount": "10.00", "api_refund": True, "api_restock": False, "reason": "late"}
    assert out["result"]["refunded_payment"] is True and out["gateway_refund"] is True
    assert [r["outcome"] for r in rows(home)] == ["pending", "ok"]


def test_refund_manual(sess, home):
    cfg(home)
    sess.replies += [ok(order()), ok({"id": 99, "amount": "1.00", "refunded_payment": False})]
    run("refund", "create", "7", "--amount", "1", "--manual", "--yes")
    assert sess.calls[1]["body"]["api_refund"] is False


def test_refund_dry_run_and_yes(sess, home):
    cfg(home, max_refund={"USD": "5"})
    sess.replies.append(ok(order()))
    out = json.loads(run("refund", "create", "7", "--amount", "10", "--dry-run").output)
    assert out["allowed"] is False and "max_refund" in out["blocked_by"] and not rows(home)
    sess.replies.append(ok(order()))
    r = run("refund", "create", "7", "--amount", "1")
    assert r.exit_code == 1 and "--yes" in json.loads(r.output)["error"] and len(sess.calls) == 2


def test_refund_5xx_blocks_until_resolved(sess, home):
    cfg(home)
    sess.replies += [ok(order()), FakeResp(502, "<html>")]
    assert run("refund", "create", "7", "--amount", "1", "--yes").exit_code == 1
    key = rows(home)[-1]["key"]
    r = run("order", "note", "7", "--text", "hi")
    assert r.exit_code == 1 and key in json.loads(r.output)["error"] and len(sess.calls) == 2
    run("audit", "resolve", "--key", key, "--outcome", "failed")
    sess.replies.append(ok({"id": 5}))
    assert run("order", "note", "7", "--text", "hi").exit_code == 0


def test_refund_over_left_refused_before_write(sess, home):
    cfg(home)
    sess.replies.append(ok(order(refunds_=[(1, "-45.00")])))
    r = run("refund", "create", "7", "--amount", "6", "--yes")
    assert r.exit_code == 1 and "more than is left" in json.loads(r.output)["error"] and len(sess.calls) == 1


def test_live_refund_needs_caps(sess, home):
    (home / "config.json").write_text("{}")
    sess.replies.append(ok(order()))
    r = run("--live", "refund", "create", "7", "--amount", "1", "--yes")
    assert "Live refunds need" in json.loads(r.output)["error"]


def test_order_complete(sess, home):
    cfg(home)
    sess.replies += [ok(order()), ok({"id": 7, "status": "completed"})]
    out = json.loads(run("order", "complete", "7", "--yes").output)
    assert sess.calls[1]["method"] == "PUT" and sess.calls[1]["body"] == {"status": "completed"}
    assert out["result"]["status"] == "completed"
    sess.replies.append(ok(order(status="completed")))
    assert run("order", "complete", "7", "--yes").exit_code == 1


def test_customer_note_needs_yes_private_note_does_not(sess, home):
    cfg(home)
    r = run("order", "note", "7", "--text", "UPS 1Z", "--customer")
    assert r.exit_code == 1 and not sess.calls
    sess.replies.append(ok({"id": 3}))
    assert run("order", "note", "7", "--text", "internal").exit_code == 0
    assert sess.calls[0]["body"] == {"note": "internal", "customer_note": False}


def test_checkout_link(sess, home):
    cfg(home)
    sess.replies.append(ok({"id": 8, "total": "20.00", "currency": "USD",
                            "payment_url": f"{URL}/checkout/order-pay/8/?pay_for_order=true&key=wc_order_x"}))
    out = json.loads(run("checkout-link", "create", "--product", "12", "--quantity", "2").output)
    assert "order-pay/8" in out["result"]["payment_url"]
    assert sess.calls[0]["body"]["set_paid"] is False and sess.calls[0]["body"]["status"] == "pending"


def test_checkout_link_without_payment_url_warns(sess, home):
    cfg(home)
    sess.replies.append(ok({"id": 8, "total": "20.00", "currency": "USD"}))
    out = json.loads(run("checkout-link", "create", "--product", "12").output)
    assert out["result"]["payment_url"] is None and "wp-admin" in out["result"]["warning"]


def test_bad_ids_refused(sess, home):
    cfg(home)
    for args in [["order", "get", "7/../x"], ["refund", "create", "a", "--amount", "1", "--yes"],
                 ["checkout-link", "create", "--product", "x"]]:
        assert run(*args).exit_code == 1
    assert not sess.calls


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
