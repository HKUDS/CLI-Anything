"""The write rule over every history of earlier attempts: no write is sent
while any attempt in the same mode has an unknown outcome, and every write
that is sent gets a new key."""

import itertools

import pytest

from cli_anything.stripe.core.attempts import OPEN, Attempt, decide, find, load, refund_total

STATES = ["pending", "unknown", "ok", "failed"]
ONE = [(s, m, act) for s in STATES for m in ("test", "live")
       for act in ("refund.create", "product.create", "subscription.cancel")]
HISTORIES = [()] + [(x,) for x in ONE] + list(itertools.product(ONE, ONE))


def _attempts(history):
    return [Attempt(key=f"K{i}", action=act, mode=m, first_ts="2026-12-07T10:00:00+00:00",
                    state=s) for i, (s, m, act) in enumerate(history)]


@pytest.mark.parametrize("method", ["POST", "DELETE"])
@pytest.mark.parametrize("mode", ["test", "live"])
def test_decide_over_every_history(mode, method):
    for history in HISTORIES:
        atts = _attempts(history)
        d = decide(atts, mode, method)
        blocking = [a for a in atts if a.mode == mode and a.state in OPEN]
        if blocking:
            assert not d.send and d.resolve == blocking[0].key and "audit resolve" in d.reason
            continue
        assert d.send, history
        assert d.audit_key and d.audit_key not in {a.key for a in atts}
        assert d.key == (d.audit_key if method == "POST" else None)


def test_every_send_gets_a_new_key():
    keys = {decide([], "live", "POST").key for _ in range(50)}
    assert len(keys) == 50


def _rows(*specs):
    return [{"ts": ts, "action": "refund.create", "mode": "live", "currency": "usd",
             "amount": amt, "audit_key": k,
             **({"ok": True, "id": "re_" + k} if out == "ok" else {"ok": False, "outcome": out})}
            for k, out, amt, ts in specs]


T, Y = "2026-12-07T10:00:00+00:00", "2026-12-06T23:59:00+00:00"


@pytest.mark.parametrize("specs,want", [
    ([("A", "pending", 100, T)], 100),
    ([("A", "pending", 100, T), ("A", "unknown", 100, T)], 100),
    ([("A", "pending", 100, T), ("A", "failed", 100, T)], 0),
    ([("A", "pending", 100, T), ("A", "ok", 100, T)], 100),
    ([("A", "pending", 100, T), ("B", "pending", 200, T)], 300),
    ([("A", "pending", 500, Y), ("A", "ok", 500, T)], 0),      # sent yesterday: yesterday's
    ([("A", "pending", 500, Y), ("A", "unknown", 500, Y)], 0),  # open: blocks writes instead
])
def test_refund_total(specs, want):
    assert refund_total(load(_rows(*specs)), "usd", "live", "2026-12-07") == want


def test_keyless_row_is_its_own_attempt():
    atts = load([{"action": "refund.create", "mode": "live", "ok": False},
                 {"action": "refund.create", "mode": "live", "ok": True, "id": "re_1"}])
    assert [(a.key, a.state) for a in atts] == [("row-0", "unknown"), ("row-1", "ok")]
    assert find(atts, "row-0").open
