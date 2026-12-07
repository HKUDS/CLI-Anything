"""The write rule over every history of earlier attempts: no write is sent
while any attempt in the same mode has an unknown outcome, and every write
that is sent gets a new key."""

import itertools

import pytest

from cli_anything.porkbun.core.attempts import OPEN, Attempt, decide, find, load, spend_total

STATES = ["pending", "unknown", "ok", "failed"]
ONE = [(s, m, act) for s in STATES for m in ("sandbox", "live")
       for act in ("domain.register", "domain.renew", "domain.auto_renew")]
HISTORIES = [()] + [(x,) for x in ONE] + list(itertools.product(ONE, ONE))
SPEND = {"domain.register", "domain.renew"}


def _attempts(history):
    return [Attempt(key=f"K{i}", action=act, mode=m, first_ts="2026-12-07T10:00:00+00:00",
                    state=s) for i, (s, m, act) in enumerate(history)]


@pytest.mark.parametrize("mode", ["sandbox", "live"])
def test_decide_over_every_history(mode):
    for history in HISTORIES:
        atts = _attempts(history)
        d = decide(atts, mode)
        blocking = [a for a in atts if a.mode == mode and a.state in OPEN]
        if blocking:
            assert not d.send and d.resolve == blocking[0].key and "audit resolve" in d.reason
            continue
        assert d.send, history
        assert d.key and d.key not in {a.key for a in atts}


def test_every_send_gets_a_new_key():
    assert len({decide([], "live").key for _ in range(50)}) == 50


T, Y = "2026-12-07T10:00:00+00:00", "2026-12-06T23:59:00+00:00"


def _rows(*specs, action="domain.register"):
    return [{"ts": ts, "action": action, "mode": "live", "cost": cost, "idempotency_key": k,
             **({"ok": True, "order_id": 1} if out == "ok" else {"ok": False, "outcome": out})}
            for k, out, cost, ts in specs]


@pytest.mark.parametrize("specs,want", [
    ([("A", "pending", 100, T)], 100),
    ([("A", "pending", 100, T), ("A", "unknown", 100, T)], 100),
    ([("A", "pending", 100, T), ("A", "failed", 100, T)], 0),
    ([("A", "pending", 700, T), ("A", "ok", 0, T)], 700),        # keeps the reserved cost
    ([("A", "pending", 100, T), ("B", "pending", 200, T)], 300),
    ([("A", "pending", 500, Y), ("A", "ok", 500, T)], 0),        # sent yesterday: yesterday's
])
def test_spend_total(specs, want):
    assert spend_total(load(_rows(*specs)), "live", "2026-12-07", SPEND) == want


def test_spend_total_ignores_non_purchases():
    rows = _rows(("A", "ok", 100, T), action="domain.auto_renew")
    assert spend_total(load(rows), "live", "2026-12-07", SPEND) == 0


def test_keyless_row_is_its_own_attempt():
    atts = load([{"action": "domain.renew", "mode": "live", "ok": False},
                 {"action": "domain.renew", "mode": "live", "ok": True}])
    assert [(a.key, a.state) for a in atts] == [("row-0", "unknown"), ("row-1", "ok")]
    assert find(atts, "row-0").open
