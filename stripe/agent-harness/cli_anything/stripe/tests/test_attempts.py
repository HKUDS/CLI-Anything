"""Every combination of earlier attempts × key choice, checked against the
rules that keep a write from happening twice. A new rule in decide() that
misses a case fails here."""

import itertools
from datetime import datetime, timedelta, timezone

import pytest

from cli_anything.stripe.core.attempts import (
    KEY_TTL_HOURS,
    OPEN,
    Attempt,
    decide,
    load,
    refund_total,
)

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
AGES = {"fresh": NOW - timedelta(hours=1), "stale": NOW - timedelta(hours=KEY_TTL_HOURS + 1)}
STATES = ["pending", "unknown", "ok", "failed"]
REQ = "req-mine"
SIB = "req-sibling"   # same charge, other --amount / --reason
LEGACY = None         # row from before request_id: could be any refund
SCOPE = {REQ: "charge:ch_1", SIB: "charge:ch_1", LEGACY: "legacy:POST /v1/refunds",
         "req-other": "charge:ch_2"}


def _attempt(key, req, state, age):
    return Attempt(key=key, request_id=req, scope=SCOPE[req], action="refund.create", mode="live",
                   first_ts=AGES[age].isoformat(), state=state, amount=100, currency="usd",
                   object_id=f"re_{key}" if state == "ok" else None)


ONE = [(k, r, s, a) for k in ("K1", "K2") for r in (REQ, SIB, LEGACY, "req-other")
       for s in STATES for a in AGES]
HISTORIES = [()] + [(x,) for x in ONE] + [(x, y) for x, y in itertools.product(ONE, ONE)
                                          if (x[0], x[1]) != (y[0], y[1])]
CASES = [(h, e) for h in HISTORIES for e in (None, "K1", "K2", "K3")]


def _check(history, explicit):
    atts = [_attempt(*x) for x in history]
    d = decide(atts, REQ, "live", "POST", explicit=explicit, now=NOW, scope=SCOPE[REQ],
               path="/v1/refunds")
    mine = [a for a in atts if a.request_id == REQ]
    open_ = [a for a in mine if a.state in OPEN]
    scope_open = [a for a in atts if a.scope in (SCOPE[REQ], SCOPE[LEGACY]) and a.state in OPEN]
    if not d.send:
        assert d.reason
        if d.resolve:
            assert any(a.key == d.resolve and a.state in OPEN for a in scope_open)
        return d
    # S5: nothing else may be unresolved on the same charge, whatever its params.
    assert all(a.request_id == REQ for a in scope_open), "sent while the same charge is unresolved"
    # S1: an unknown outcome past the key TTL blocks every write of that request.
    assert not any(a.expired(NOW) for a in open_), "sent past a stale open attempt"
    # S2: never a second key while another attempt of this request may have happened.
    assert all(a.key == d.key for a in open_), "new key while an attempt is open"
    used = [a for a in atts if a.key == d.key]
    # S3: a reused key belongs to this request and is still inside Stripe's TTL.
    assert all(a.request_id == REQ for a in used), "key reused across requests"
    assert not any(a.expired(NOW) and a.state != "failed" for a in used), "expired key resent"
    # S4: a key the user gave is sent as is, never swapped.
    if explicit:
        assert d.key == explicit
    return d


def test_decide_never_double_writes():
    """All CASES (over 14000). Failures are listed together, one per broken rule."""
    assert len(CASES) > 14000
    broken = {}
    for history, explicit in CASES:
        try:
            _check(history, explicit)
        except AssertionError as e:
            broken.setdefault(str(e).split("\n")[0], (history, explicit))
    assert not broken, broken


def test_liveness():
    # Nothing logged: a write goes out with a new key.
    d = _check((), None)
    assert d.send and d.key and not d.replay
    # Fresh unknown: the retry replays its key.
    d = _check((("K1", REQ, "unknown", "fresh"),), None)
    assert d.send and d.key == "K1" and d.replay
    # Done before: a new command is a new write.
    d = _check((("K1", REQ, "ok", "fresh"),), None)
    assert d.send and d.key not in ("K1", None)
    # Stale unknown: refused, and the user is told which key to settle.
    d = _check((("K1", REQ, "unknown", "stale"),), None)
    assert not d.send and d.resolve == "K1"


def test_delete_gets_audit_id_and_no_key():
    d = decide([], REQ, "live", "DELETE", now=NOW)
    assert d.send and d.key is None and d.audit_key


def _rows(*specs):
    return [{"ts": "2026-12-07T10:00:00+00:00", "action": "refund.create", "mode": "live",
             "currency": "usd", "amount": amt, "audit_key": k, "request_id": "r",
             **({"ok": True, "id": oid} if out == "ok" else {"ok": False, "outcome": out})}
            for k, out, amt, oid in specs]


@pytest.mark.parametrize("specs,want", [
    ([("A", "pending", 100, None)], 100),
    ([("A", "pending", 100, None), ("A", "unknown", 100, None)], 100),
    ([("A", "pending", 100, None), ("A", "failed", 100, None)], 0),
    ([("A", "pending", 700, None), ("A", "ok", 500, "re_1")], 700),   # keeps reserved max
    ([("A", "ok", 300, "re_1"), ("B", "ok", 300, "re_1")], 300),      # same refund id once
    ([("A", "pending", 100, None), ("B", "pending", 200, None)], 300),
])
def test_refund_total(specs, want):
    assert refund_total(load(_rows(*specs)), "usd", "live", "2026-12-07") == want


Y, T, M = "2026-12-06T23:59:00+00:00", "2026-12-07T00:01:00+00:00", "2026-12-08T09:00:00+00:00"


def _dated(*rows):
    return [{"ts": ts, "action": "refund.create", "mode": "live", "amount": 500, "currency": "usd",
             "audit_key": k, "idempotency_key": k, "request_id": "r",
             **({"ok": True, "id": "re_" + k} if out == "ok" else {"ok": False, "outcome": out})}
            for k, out, ts in rows]


@pytest.mark.parametrize("rows,day,want", [
    ([("A", "pending", Y), ("A", "unknown", Y), ("A", "pending", T), ("A", "ok", T)], "2026-12-07", 500),
    ([("A", "pending", Y), ("A", "unknown", Y), ("A", "pending", T), ("A", "ok", T)], "2026-12-06", 500),
    ([("A", "pending", Y), ("A", "unknown", Y)], "2026-12-07", 500),
    ([("A", "pending", Y), ("A", "unknown", Y)], "2026-12-08", 500),
    ([("A", "pending", Y), ("A", "ok", Y)], "2026-12-07", 0),
    ([("A", "pending", Y), ("A", "unknown", Y), ("A", "failed", T)], "2026-12-07", 0),
    ([("A", "pending", M)], "2026-12-07", 0),
])
def test_refund_total_counts_every_day_a_refund_could_happen(rows, day, want):
    assert refund_total(load(_dated(*rows)), "usd", "live", day) == want


def test_refund_total_excludes_replayed_key():
    atts = load(_rows(("A", "unknown", 100, None), ("B", "ok", 50, "re_2")))
    assert refund_total(atts, "usd", "live", "2026-12-07", exclude_key="A") == 50
