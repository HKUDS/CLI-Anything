"""Every combination of earlier attempts, checked against the rules that keep
a purchase from happening twice. A new rule in decide() that misses a case
fails here."""

import itertools
from datetime import datetime, timedelta, timezone

import pytest

from cli_anything.porkbun.core.attempts import (
    KEY_TTL_HOURS,
    OPEN,
    Attempt,
    decide,
    load,
    spend_total,
)

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
AGES = {"fresh": NOW - timedelta(hours=1), "stale": NOW - timedelta(hours=KEY_TTL_HOURS + 1)}
STATES = ["pending", "unknown", "ok", "failed"]
REQ = "req-mine"
SIB = "req-sibling"   # same domain + action, other params
LEGACY = None         # row written before request_id existed
SCOPE = {REQ: "domain.register:x.com", SIB: "domain.register:x.com", LEGACY: "domain.register:x.com",
         "req-other": "domain.register:y.com"}
SPEND = {"domain.register", "domain.renew"}


def _attempt(key, req, state, age):
    return Attempt(key=key, request_id=req, scope=SCOPE[req], action="domain.register", mode="live",
                   first_ts=AGES[age].isoformat(), state=state, amount=1000,
                   object_id=f"o_{key}" if state == "ok" else None)


ONE = [(k, r, s, a) for k in ("K1", "K2", "K3") for r in (REQ, SIB, LEGACY, "req-other")
       for s in STATES for a in AGES]
HISTORIES = [()] + [(x,) for x in ONE] + [(x, y) for x, y in itertools.product(ONE, ONE)
                                          if (x[0], x[1]) != (y[0], y[1])]


def _check(history):
    atts = [_attempt(*x) for x in history]
    d = decide(atts, REQ, "live", now=NOW, scope=SCOPE[REQ])
    mine = [a for a in atts if a.request_id == REQ]
    open_ = [a for a in mine if a.state in OPEN]
    scope_open = [a for a in atts if a.scope == SCOPE[REQ] and a.state in OPEN]
    if not d.send:
        assert d.reason
        if d.resolve:
            assert any(a.key == d.resolve and a.state in OPEN for a in scope_open)
        return d
    # Nothing else may be unresolved for the same domain, whatever its params.
    assert all(a.request_id == REQ for a in scope_open), "sent while the same domain is unresolved"
    assert not any(a.expired(NOW) for a in open_), "sent past a stale open attempt"
    assert all(a.key == d.key for a in open_), "new key while an attempt is open"
    used = [a for a in atts if a.key == d.key]
    assert all(a.request_id == REQ for a in used), "key reused across requests"
    assert not any(a.expired(NOW) and a.state != "failed" for a in used), "expired key resent"
    # A replay resends the replayed attempt's cost, not a new quote.
    assert (d.attempt is not None) == d.replay
    if d.replay:
        assert d.attempt.key == d.key and d.attempt.state in OPEN
    return d


def test_decide_never_double_buys():
    """All HISTORIES (over 8500). Failures are listed together, one per broken rule."""
    assert len(HISTORIES) > 8500
    broken = {}
    for history in HISTORIES:
        try:
            _check(history)
        except AssertionError as e:
            broken.setdefault(str(e).split("\n")[0], history)
    assert not broken, broken


def test_liveness():
    d = _check(())
    assert d.send and d.key and not d.replay
    d = _check((("K1", REQ, "unknown", "fresh"),))
    assert d.send and d.key == "K1" and d.replay and d.attempt.amount == 1000
    d = _check((("K1", REQ, "ok", "fresh"),))
    assert d.send and d.key != "K1" and not d.replay      # renew again = new order
    d = _check((("K1", REQ, "unknown", "stale"),))
    assert not d.send and d.resolve == "K1"


def _rows(*specs):
    return [{"ts": "2026-12-07T10:00:00+00:00", "action": "domain.renew", "mode": "live",
             "cost": cost, "idempotency_key": k, "request_id": "r",
             **({"ok": True, "order_id": oid} if out == "ok" else {"ok": False, "outcome": out})}
            for k, out, cost, oid in specs]


@pytest.mark.parametrize("specs,want", [
    ([("A", "pending", 100, None)], 100),
    ([("A", "pending", 100, None), ("A", "unknown", 100, None)], 100),
    ([("A", "pending", 100, None), ("A", "failed", 100, None)], 0),
    ([("A", "pending", 700, None), ("A", "ok", 500, 1)], 700),
    ([("A", "ok", 300, 1), ("B", "ok", 300, 1)], 300),
    ([("A", "pending", 100, None), ("B", "pending", 200, None)], 300),
])
def test_spend_total(specs, want):
    assert spend_total(load(_rows(*specs)), "live", "2026-12-07", SPEND) == want


Y, T, M = "2026-12-06T23:59:00+00:00", "2026-12-07T00:01:00+00:00", "2026-12-08T09:00:00+00:00"


def _dated(*rows):
    return [{"ts": ts, "action": "domain.renew", "mode": "live", "cost": 500,
             "idempotency_key": k, "request_id": "r",
             **({"ok": True, "order_id": k} if out == "ok" else {"ok": False, "outcome": out})}
            for k, out, ts in rows]


@pytest.mark.parametrize("rows,day,want", [
    # Sent yesterday, timed out, accepted on today's replay: counts today too.
    ([("A", "pending", Y), ("A", "unknown", Y), ("A", "pending", T), ("A", "ok", T)], "2026-12-07", 500),
    ([("A", "pending", Y), ("A", "unknown", Y), ("A", "pending", T), ("A", "ok", T)], "2026-12-06", 500),
    # Still open from yesterday: reserved today as well.
    ([("A", "pending", Y), ("A", "unknown", Y)], "2026-12-07", 500),
    ([("A", "pending", Y), ("A", "unknown", Y)], "2026-12-08", 500),
    # Settled yesterday: not today.
    ([("A", "pending", Y), ("A", "ok", Y)], "2026-12-07", 0),
    # Failed: never.
    ([("A", "pending", Y), ("A", "unknown", Y), ("A", "failed", T)], "2026-12-07", 0),
    # Started tomorrow: not today.
    ([("A", "pending", M)], "2026-12-07", 0),
])
def test_spend_total_counts_every_day_an_attempt_could_charge(rows, day, want):
    assert spend_total(load(_dated(*rows)), "live", day, SPEND) == want


def test_spend_total_excludes_replayed_key_and_other_actions():
    rows = _rows(("A", "unknown", 100, None), ("B", "ok", 50, 2))
    rows.append({**rows[0], "action": "domain.auto_renew", "idempotency_key": "C", "cost": 999})
    assert spend_total(load(rows), "live", "2026-12-07", SPEND, exclude_key="A") == 50
