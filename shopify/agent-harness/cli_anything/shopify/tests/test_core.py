"""Unit tests with a fake GraphQL session. No network, no token, no store."""

import json
from decimal import Decimal

import pytest
from click.testing import CliRunner

from cli_anything.shopify import shopify_cli as cli_mod
from cli_anything.shopify.core import refunds
from cli_anything.shopify.core import storeguard as sg
from cli_anything.shopify.core.client import ShopifyClient, ShopifyError, gid

STORE = "dev-shop.myshopify.com"
TOKEN = "shpat_SECRET123"


class FakeResp:
    def __init__(self, status, body):
        self.status_code = status
        self._text = body if isinstance(body, str) else json.dumps(body)

    def json(self, **kw):
        return json.loads(self._text, **kw)


class FakeSession:
    def __init__(self):
        self.replies, self.calls = [], []

    def post(self, url, json=None, timeout=None, headers=None):
        self.calls.append({"url": url, "body": json, "headers": headers})
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def ok(data):
    return FakeResp(200, {"data": data})


def money(a, cur="USD"):
    return {"shopMoney": {"amount": a, "currencyCode": cur}}


def tx(id_, kind, amount, status="SUCCESS", parent=None, gateway="bogus"):
    return {"id": f"gid://shopify/OrderTransaction/{id_}", "kind": kind, "status": status, "gateway": gateway,
            "amountSet": money(amount),
            "parentTransaction": {"id": f"gid://shopify/OrderTransaction/{parent}"} if parent else None}


def order(txs, fos=(("1", "OPEN"),), more_lines=False, more_fos=False, paid_in="USD"):
    return {"order": {"id": "gid://shopify/Order/1001", "name": "#1001", "test": True,
                      "presentmentCurrencyCode": paid_in,
                      "currentTotalPriceSet": money("50.00"), "totalRefundedSet": money("0.00"),
                      "lineItems": {"nodes": [], "pageInfo": {"hasNextPage": more_lines}},
                      "fulfillmentOrders": {"nodes": [{"id": f"gid://shopify/FulfillmentOrder/{i}", "status": s}
                                                      for i, s in fos],
                                            "pageInfo": {"hasNextPage": more_fos}},
                      "transactions": txs}}


# ── pure ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("paid_in", ["EUR", None])
def test_refund_plan_refuses_other_presentment_currency(paid_in):
    o = order([tx("1", "SALE", "50.00")], paid_in=paid_in)["order"]
    with pytest.raises(ShopifyError, match="Multi-currency"):
        refunds.plan(o, Decimal("1"))


def test_gid():
    assert gid("Order", "12") == "gid://shopify/Order/12"
    assert gid("Order", "gid://shopify/Order/12") == "gid://shopify/Order/12"
    for bad in ["gid://shopify/Product/12", "12; drop", "../1"]:
        with pytest.raises(ValueError):
            gid("Order", bad)


def test_refund_plan_picks_payment_with_enough_left():
    o = order([tx(1, "SALE", "30.00"), tx(2, "SALE", "20.00"), tx(3, "REFUND", "25.00", parent=1),
               tx(4, "REFUND", "99.00", status="FAILURE", parent=2)])["order"]
    p = refunds.plan(o, Decimal("10"))
    assert p["parent_id"].endswith("/2") and p["left_on_payment"] == "20.00" and p["refundable_total"] == "25.00"
    assert refunds.plan(o, Decimal("5"))["parent_id"].endswith("/1")


def test_refund_plan_refuses_over_any_one_payment():
    o = order([tx(1, "SALE", "30.00"), tx(2, "CAPTURE", "20.00")])["order"]
    with pytest.raises(ShopifyError, match="most on one payment: 30.00, whole order: 50.00"):
        refunds.plan(o, Decimal("31"))


@pytest.mark.parametrize("txs", [
    [tx(1, "SALE", "30.00"), {**tx(2, "REFUND", "5.00"), "parentTransaction": None}],  # orphan refund
    [{**tx(1, "SALE", "30.00"), "amountSet": None}],
    [{**tx(1, "SALE", "30.00"), "amountSet": money("30.00", "EUR")}],
    None,
])
def test_refund_plan_unreadable_order_refused(txs):
    with pytest.raises(ShopifyError):
        refunds.plan(order(txs)["order"], Decimal("1"))


# ── client ───────────────────────────────────────────────────────────


def client():
    s = FakeSession()
    return ShopifyClient(STORE, TOKEN, session=s), s


def test_query_shape_and_errors():
    c, s = client()
    s.replies.append(ok({"shop": {"name": "x"}}))
    assert c.query("{ shop { name } }") == {"shop": {"name": "x"}}
    assert s.calls[0]["url"] == f"https://{STORE}/admin/api/2026-10/graphql.json"
    assert s.calls[0]["headers"]["X-Shopify-Access-Token"] == TOKEN
    s.replies.append(FakeResp(200, {"errors": [{"message": "slow", "extensions": {"code": "THROTTLED"}}]}))
    with pytest.raises(ShopifyError) as e:
        c.query("{ x }")
    assert e.value.retryable
    s.replies.append(OSError(f"boom {TOKEN}"))
    with pytest.raises(ShopifyError) as e:
        c.query("{ x }")
    assert TOKEN not in str(e.value)


@pytest.mark.parametrize("reply,state", [
    (FakeResp(200, {"data": {"m": {"userErrors": [{"field": ["amount"], "message": "too much"}]}}}), "failed"),
    (FakeResp(200, {"errors": [{"message": "x", "extensions": {"code": "THROTTLED"}}]}), "failed"),
    (FakeResp(200, {"errors": [{"message": "x", "extensions": {"code": "INTERNAL_SERVER_ERROR"}}]}), "unknown"),
    (FakeResp(422, {"errors": "bad"}), "failed"),
    (FakeResp(502, "<html>"), "unknown"),
    (FakeResp(200, {"data": {"m": None}}), "unknown"),
    (OSError("reset"), "unknown"),
])
def test_mutation_outcomes(reply, state):
    c, s = client()
    s.replies.append(reply)
    with pytest.raises(sg.Outcome) as e:
        c.mutate("mutation { m }", {}, "m")
    assert e.value.state == state


# ── CLI ──────────────────────────────────────────────────────────────


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLI_ANYTHING_SHOPIFY_HOME", str(tmp_path))
    monkeypatch.setenv("SHOPIFY_STORE", STORE)
    monkeypatch.setenv("SHOPIFY_ACCESS_TOKEN", TOKEN)
    return tmp_path


@pytest.fixture
def sess(home, monkeypatch):
    s = FakeSession()
    monkeypatch.setattr(cli_mod, "_client_factory", lambda store, tok: ShopifyClient(store, tok, session=s))
    return s


def cfg(home, **kw):
    (home / "config.json").write_text(json.dumps({"test_stores": [STORE], **kw}))


def run(*args):
    return CliRunner().invoke(cli_mod.cli, ["--json", *args])


def audit_rows(home):
    return sg.Audit(home / "audit.jsonl").rows()


def test_live_store_needs_live_flag_even_to_read(sess, home):
    r = run("order", "list")
    assert r.exit_code == 1 and "--live" in json.loads(r.output)["error"] and not sess.calls


def test_live_flag_on_test_store_refused(sess, home):
    cfg(home)
    assert run("--live", "status").exit_code == 1


def test_status(sess, home):
    cfg(home)
    sess.replies.append(ok({"shop": {"name": "Dev", "myshopifyDomain": STORE, "currencyCode": "USD"}}))
    out = json.loads(run("status").output)
    assert out["mode"] == "test" and out["currency"] == "USD" and out["open_attempts"] == []


def test_order_list_pages(sess, home):
    cfg(home)
    sess.replies += [ok({"orders": {"nodes": [{"id": "a"}], "pageInfo": {"hasNextPage": True, "endCursor": "c1"}}}),
                     ok({"orders": {"nodes": [{"id": "b"}], "pageInfo": {"hasNextPage": False}}})]
    out = json.loads(run("order", "list", "--limit", "5").output)
    assert [o["id"] for o in out["data"]] == ["a", "b"]
    assert sess.calls[1]["body"]["variables"]["after"] == "c1"


def test_refund_dry_run_sends_nothing_and_shows_caps(sess, home):
    cfg(home, max_refund={"USD": "5.00"})
    sess.replies.append(ok(order([tx(1, "SALE", "50.00")])))
    out = json.loads(run("refund", "create", "1001", "--amount", "10", "--dry-run").output)
    assert out["dry_run"] and out["allowed"] is False and "max_refund" in out["blocked_by"]
    assert out["amount"] == "10" and out["parent_id"].endswith("/1") and out["gateway"] == "bogus"
    assert len(sess.calls) == 1 and not audit_rows(home)


def test_refund_needs_yes(sess, home):
    cfg(home)
    sess.replies.append(ok(order([tx(1, "SALE", "50.00")])))
    r = run("refund", "create", "1001", "--amount", "10")
    assert r.exit_code == 1 and "--yes" in json.loads(r.output)["error"] and len(sess.calls) == 1


def test_refund_sends_idempotent_key_and_audits(sess, home):
    cfg(home)
    sess.replies += [ok(order([tx(1, "SALE", "50.00")])),
                     ok({"refundCreate": {"refund": {"id": "gid://shopify/Refund/9"}, "userErrors": []}})]
    out = json.loads(run("refund", "create", "1001", "--amount", "10.00", "--yes").output)
    body = sess.calls[1]["body"]
    assert "@idempotent(key: $key)" in body["query"] and body["variables"]["key"] == out["key"]
    assert "presentmentCurrencyCode" in sess.calls[0]["body"]["query"]
    t = body["variables"]["input"]["transactions"][0]
    assert t == {"orderId": "gid://shopify/Order/1001", "parentId": "gid://shopify/OrderTransaction/1",
                 "kind": "REFUND", "gateway": "bogus", "amount": "10.00"}
    rows = audit_rows(home)
    assert [r["outcome"] for r in rows] == ["pending", "ok"] and rows[0]["amount"] == "10.00"


def test_refund_timeout_blocks_every_write_until_resolved(sess, home):
    cfg(home)
    sess.replies += [ok(order([tx(1, "SALE", "50.00")])), OSError("timeout")]
    r = run("refund", "create", "1001", "--amount", "10", "--yes")
    out = json.loads(r.output)
    assert r.exit_code == 1 and "audit resolve" in out["error"]
    key = audit_rows(home)[-1]["key"]
    sess.replies += [ok(order([tx(1, "SALE", "50.00")]))]
    r = run("order", "fulfill", "1001", "--yes")
    assert r.exit_code == 1 and key in json.loads(r.output)["error"] and len(sess.calls) == 3
    assert json.loads(run("audit", "resolve", "--key", key, "--outcome", "ok").output)["outcome"] == "ok"
    sess.replies += [ok(order([tx(1, "SALE", "50.00")])),
                     ok({"fulfillmentCreate": {"fulfillment": {"id": "f1"}, "userErrors": []}})]
    assert run("order", "fulfill", "1001", "--yes").exit_code == 0


def test_user_errors_are_failed_and_do_not_block(sess, home):
    cfg(home)
    sess.replies += [ok(order([tx(1, "SALE", "50.00")])),
                     ok({"refundCreate": {"refund": None, "userErrors": [{"field": ["x"], "message": "no"}]}})]
    r = run("refund", "create", "1001", "--amount", "10", "--yes")
    assert r.exit_code == 1 and json.loads(r.output)["type"] == "GuardError"
    assert audit_rows(home)[-1]["outcome"] == "failed"
    assert not [a for a in sg.attempts(audit_rows(home)) if a.open]


def test_daily_cap_counts_open_and_ok_not_failed(sess, home):
    cfg(home, daily_refund_cap={"USD": "25.00"})
    a = sg.Audit(home / "audit.jsonl")
    for key, outcome, amt in [("k1", "ok", "10.00"), ("k2", "failed", "50.00")]:
        a.append({"key": key, "action": "refund.create", "mode": "test", "amount": amt, "currency": "USD",
                  "outcome": "pending"})
        a.append({"key": key, "action": "refund.create", "mode": "test", "outcome": outcome})
    sess.replies.append(ok(order([tx(1, "SALE", "50.00")])))
    r = run("refund", "create", "1001", "--amount", "16", "--yes")
    assert r.exit_code == 1 and "daily_refund_cap" in json.loads(r.output)["error"] and len(sess.calls) == 1
    sess.replies += [ok(order([tx(1, "SALE", "50.00")])),
                     ok({"refundCreate": {"refund": {"id": "r"}, "userErrors": []}})]
    assert run("refund", "create", "1001", "--amount", "15", "--yes").exit_code == 0


def test_live_refund_needs_caps(sess, home):
    (home / "config.json").write_text(json.dumps({"test_stores": []}))
    sess.replies.append(ok(order([tx(1, "SALE", "50.00")])))
    r = run("--live", "refund", "create", "1001", "--amount", "1", "--yes")
    assert r.exit_code == 1 and "Live refunds need" in json.loads(r.output)["error"]


def test_bad_amount_refused_before_any_call(sess, home):
    cfg(home)
    for bad in ["0", "-1", "abc", "1.0001", "NaN"]:
        assert run("refund", "create", "1001", "--amount", bad, "--yes").exit_code == 1
    assert not sess.calls


def test_fulfill_only_open_fulfillment_orders(sess, home):
    cfg(home)
    sess.replies += [ok(order([], fos=[("1", "OPEN"), ("2", "CLOSED"), ("3", "IN_PROGRESS")])),
                     ok({"fulfillmentCreate": {"fulfillment": {"id": "f"}, "userErrors": []}})]
    out = json.loads(run("order", "fulfill", "1001", "--tracking-number", "1Z", "--yes").output)
    f = sess.calls[1]["body"]["variables"]["f"]
    assert [x["fulfillmentOrderId"][-1] for x in f["lineItemsByFulfillmentOrder"]] == ["1", "3"]
    assert f["trackingInfo"] == {"number": "1Z"} and f["notifyCustomer"] is False and out["ok"]


def test_fulfill_nothing_open(sess, home):
    cfg(home)
    sess.replies.append(ok(order([], fos=[("1", "CLOSED")])))
    assert run("order", "fulfill", "1001", "--yes").exit_code == 1 and len(sess.calls) == 1


def test_checkout_link(sess, home):
    cfg(home)
    sess.replies.append(ok({"draftOrderCreate": {"draftOrder": {
        "id": "gid://shopify/DraftOrder/5", "invoiceUrl": "https://dev-shop.myshopify.com/1/invoices/abc",
        "totalPriceSet": money("20.00")}, "userErrors": []}}))
    out = json.loads(run("checkout-link", "create", "--variant", "77", "--quantity", "2").output)
    assert out["result"]["invoice_url"].endswith("/invoices/abc")
    assert sess.calls[0]["body"]["variables"]["input"]["lineItems"] == [
        {"variantId": "gid://shopify/ProductVariant/77", "quantity": 2}]


def test_checkout_link_live_needs_yes(sess, home):
    (home / "config.json").write_text("{}")
    r = run("--live", "checkout-link", "create", "--variant", "77")
    assert r.exit_code == 1 and "--yes" in json.loads(r.output)["error"] and not sess.calls


def test_unreadable_audit_blocks_writes(sess, home):
    cfg(home)
    (home / "audit.jsonl").write_text("not json\n")
    sess.replies.append(ok(order([tx(1, "SALE", "50.00")])))
    r = run("refund", "create", "1001", "--amount", "1", "--yes")
    assert r.exit_code == 1 and "unreadable" in json.loads(r.output)["error"] and len(sess.calls) == 1


def test_resolve_errors(sess, home):
    assert run("audit", "resolve", "--key", "nope", "--outcome", "ok").exit_code == 1


def test_missing_env(monkeypatch, home):
    monkeypatch.delenv("SHOPIFY_ACCESS_TOKEN")
    cfg(home)
    assert "SHOPIFY_ACCESS_TOKEN" in json.loads(run("status").output)["error"]
    monkeypatch.setenv("SHOPIFY_STORE", "evil.com/x")
    assert "myshopify.com" in json.loads(run("status").output)["error"]


@pytest.mark.parametrize("bad", [{"test_stores": "x"}, {"max_refund": {"USD": "-1"}},
                                 {"daily_refund_cap": {"USD": "abc"}}])
def test_bad_config(sess, home, bad):
    (home / "config.json").write_text(json.dumps(bad))
    assert run("status").exit_code == 1 and not sess.calls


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



# ── truncated nested lists (Codex #823) ──────────────────────────────


def test_order_get_reports_truncated_lists(sess, home):
    cfg(home)
    sess.replies.append(ok(order([tx(1, "SALE", "50.00")], more_lines=True)))
    out = json.loads(run("order", "get", "1001").output)
    assert out["truncated"] == ["lineItems"]
    sess.replies.append(ok(order([tx(1, "SALE", "50.00")])))
    assert json.loads(run("order", "get", "1001").output)["truncated"] == []


def test_refund_refused_when_transactions_may_be_cut(sess, home):
    cfg(home)
    many = [tx(i, "SALE", "1.00") for i in range(cli_mod.TX_LIMIT)]
    sess.replies.append(ok(order(many)))
    r = run("refund", "create", "1001", "--amount", "1", "--dry-run")
    assert r.exit_code == 1 and "more transactions" in json.loads(r.output)["error"] and len(sess.calls) == 1
    assert f"transactions(first: {cli_mod.TX_LIMIT})" in sess.calls[0]["body"]["query"]


def test_fulfill_refused_when_fulfillment_orders_cut(sess, home):
    cfg(home)
    sess.replies.append(ok(order([], more_fos=True)))
    r = run("order", "fulfill", "1001", "--yes")
    assert r.exit_code == 1 and "more fulfillment orders" in json.loads(r.output)["error"]
    assert len(sess.calls) == 1 and not audit_rows(home)


def test_product_list_flags_truncated_variants(sess, home):
    cfg(home)
    sess.replies.append(ok({"products": {"nodes": [
        {"id": "p1", "title": "Big", "status": "ACTIVE", "variantsCount": {"count": 180},
         "variants": {"nodes": [{"id": "v1"}], "pageInfo": {"hasNextPage": True}}},
        {"id": "p2", "title": "Small", "status": "ACTIVE", "variantsCount": {"count": 1},
         "variants": {"nodes": [{"id": "v2"}], "pageInfo": {"hasNextPage": False}}}],
        "pageInfo": {"hasNextPage": False}}}))
    out = json.loads(run("product", "list").output)["data"]
    assert [(p["variants_truncated"], p["variants_count"]) for p in out] == [(True, 180), (False, 1)]
