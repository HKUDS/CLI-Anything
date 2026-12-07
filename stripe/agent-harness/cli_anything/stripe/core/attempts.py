"""Write attempts: one state model for every rule about keys, retries and caps.

The audit log is a list of rows. An attempt is all rows that share one
audit_key (the idempotency key for POST, a local id for DELETE) and one
request_id. Its state is the state of its latest row:

    pending  written before the call. Stripe may or may not have done it.
    unknown  network error, 5xx, crash. Stripe may or may not have done it.
    ok       Stripe did it.
    failed   Stripe refused it (4xx). Nothing happened.

pending and unknown are "open": the outcome is not known. An attempt whose
first row is older than KEY_TTL_HOURS is "expired": Stripe keeps idempotency
keys at least 24h and may prune them after, so resending that key could be a
new write, not a replay.

Each attempt also has a scope: the thing the write changes. A refund's scope
is its charge, so a refund with another --amount or --reason is a different
request but the same scope. Other writes use their request as scope. A row
from before request_id existed doesn't say which object it changed: its
scope is every write to that endpoint (legacy_scope), until audit resolve.

decide() is the only place that picks the key for a write. One rule covers
every write, money or not: never send a POST while any attempt in the same
scope has an unknown outcome, unless it replays that attempt's own live key.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

KEY_TTL_HOURS = 23
OPEN = ("pending", "unknown")


def new_key() -> str:
    return "cli-" + uuid.uuid4().hex


def _state(row: dict) -> str:
    if row.get("ok"):
        return "ok"
    return row.get("outcome") or "unknown"


@dataclass
class Attempt:
    key: str
    request_id: str | None
    scope: str | None
    action: str | None
    mode: str | None
    first_ts: str
    state: str
    last_ts: str = ""            # ts of its latest row (when it settled)
    amount: int = 0
    currency: str | None = None
    object_id: str | None = None
    last: dict | None = None

    @property
    def open(self) -> bool:
        return self.state in OPEN

    def expired(self, now: datetime) -> bool:
        return (now - datetime.fromisoformat(self.first_ts)).total_seconds() > KEY_TTL_HOURS * 3600


def load(rows: list[dict]) -> list[Attempt]:
    """Group audit rows into attempts, oldest first. A row with no key (from
    before audit_key existed) is its own attempt: never dropped, so it
    still counts toward caps."""
    by: dict[tuple, Attempt] = {}
    for i, r in enumerate(rows):
        key = r.get("audit_key") or r.get("idempotency_key") or f"row-{i}"
        k = (key, r.get("request_id"))
        a = by.get(k)
        if a is None:
            # Rows from before scope existed: their request is their scope.
            a = by[k] = Attempt(key=key, request_id=r.get("request_id"),
                                scope=_scope_of(r),
                                action=r.get("action"),
                                mode=r.get("mode"), first_ts=r.get("ts", ""), state="pending")
        a.state = _state(r)
        a.last_ts = r.get("ts", "") or a.last_ts
        a.amount = max(a.amount, int(r.get("amount") or 0))
        a.currency = str(r.get("currency") or a.currency or "").lower() or None
        a.object_id = r.get("id") or a.object_id
        a.last = r
    return list(by.values())


def legacy_scope(method: str | None, path: str | None) -> str:
    return f"legacy:{method} {path}"


def _scope_of(row: dict) -> str:
    """Rows written before scope existed: a non-refund write's scope is its
    request. A refund's scope is its charge, which an old row doesn't name
    (the request id is a hash), so it gets the endpoint-wide legacy scope."""
    if row.get("scope"):
        return row["scope"]
    if row.get("request_id") and row.get("action") != "refund.create":
        return row["request_id"]
    return legacy_scope(row.get("method"), row.get("path"))


@dataclass(frozen=True)
class Decision:
    send: bool
    key: str | None = None       # idempotency key to send (None: send no key)
    audit_key: str | None = None
    replay: bool = False         # key belongs to an earlier attempt of this request
    reason: str | None = None    # why it was refused
    resolve: str | None = None   # attempt the user must settle with `audit resolve`


def _refuse(reason: str, resolve: str | None = None) -> Decision:
    return Decision(send=False, reason=reason, resolve=resolve)


def decide(attempts: list[Attempt], request_id: str, mode: str, method: str,
           explicit: str | None = None, now: datetime | None = None,
           scope: str | None = None, path: str | None = None) -> Decision:
    now = now or datetime.now(timezone.utc)
    scope = scope or request_id
    old = legacy_scope(method, path) if path else None
    if method != "POST":
        # Stripe takes no idempotency key on DELETE. The call itself is
        # idempotent (cancel twice → 4xx), so it needs only an audit id.
        return Decision(send=True, key=None, audit_key=new_key())
    in_scope = [a for a in attempts if a.mode == mode
                and (a.scope in (scope, old) or a.request_id == request_id)]
    mine = [a for a in in_scope if a.request_id == request_id]
    open_ = [a for a in mine if a.open]
    stale = [a for a in in_scope if a.open and a.expired(now)]
    sibling = [a for a in in_scope if a.open and a.request_id != request_id]
    if sibling and not stale:
        a = sibling[-1]
        why = ("logged before request ids existed, so it could be for the same object"
               if a.request_id is None else f"for {scope} with different params")
        return _refuse(
            f"An earlier {a.action} has no known outcome (key {a.key}, since {a.first_ts}), "
            f"{why}. Sending this one too could do both. Check Stripe, then run "
            f"`audit resolve --key {a.key} --outcome ok|failed`.", resolve=a.key)
    if stale:
        a = stale[-1]
        return _refuse(
            f"An earlier {a.action} for the same target has no known outcome since "
            f"{a.first_ts} (key {a.key}), over {KEY_TTL_HOURS}h ago. Stripe may have dropped "
            "that key, so any retry could do it twice. Check Stripe, then run "
            f"`audit resolve --key {a.key} --outcome ok|failed`.", resolve=a.key)

    if explicit:
        used = [a for a in attempts if a.key == explicit]
        if any(a.request_id != request_id for a in used):
            return _refuse(f"Idempotency key {explicit} was already used for a different request. "
                           "Pick a new key.")
        other_open = [a for a in open_ if a.key != explicit]
        if other_open:
            a = other_open[-1]
            return _refuse(
                f"An earlier {a.action} with the same params has no known outcome yet "
                f"(key {a.key}, since {a.first_ts}). A different key would be a second "
                "write. Retry without --idempotency-key to reuse that key, or check Stripe "
                f"and run `audit resolve --key {a.key} --outcome ok|failed`.", resolve=a.key)
        if used:
            a = used[-1]
            if a.expired(now) and a.state != "failed":
                what = (f"already succeeded at {a.first_ts} (id {a.object_id})" if a.state == "ok"
                        else f"was first used at {a.first_ts}")
                return _refuse(f"Idempotency key {explicit} {what}. It is over {KEY_TTL_HOURS}h "
                               "old and Stripe may have dropped it, so sending it again could "
                               "do the write twice. Check Stripe. For a new write, run without "
                               "--idempotency-key.")
            return Decision(send=True, key=explicit, audit_key=explicit, replay=a.state != "failed")
        return Decision(send=True, key=explicit, audit_key=explicit)

    if len(open_) > 1:
        a = open_[0]
        return _refuse(
            f"{len(open_)} earlier attempts of this {a.action} have no known outcome "
            f"(keys {', '.join(x.key for x in open_)}). Check Stripe and settle them with "
            f"`audit resolve --key {a.key} --outcome ok|failed`.", resolve=a.key)
    if open_:
        a = open_[0]
        if any(x.key == a.key and x.request_id != request_id for x in attempts):
            return _refuse(
                f"Key {a.key} of the open {a.action} was also used for a different request, "
                "so a replay is not safe. Check Stripe, then run "
                f"`audit resolve --key {a.key} --outcome ok|failed`.", resolve=a.key)
        return Decision(send=True, key=a.key, audit_key=a.key, replay=True)
    k = new_key()
    return Decision(send=True, key=k, audit_key=k)


def refund_total(attempts: list[Attempt], currency: str, mode: str, day: str,
                 exclude_key: str | None = None) -> int:
    """Refunds that count against today's cap, in minor units.

    Days: we don't know which send Stripe acted on (the first, or a replay
    days later), so an attempt counts on every day it could have: from the
    day it started to the day it settled; while open, every day from its
    start on. Counting one refund on two days only tightens the cap.

    open → its amount is reserved (Stripe may have refunded). ok → its amount, once per refund id.
    failed → nothing. exclude_key: the attempt the next call replays; the
    caller adds that amount itself.
    """
    total, seen = 0, set()
    for a in attempts:
        if (a.action != "refund.create" or a.mode != mode or a.currency != currency.lower()
                or not _counts_on(a, day) or a.key == exclude_key):
            continue
        if a.state == "ok":
            if a.object_id in seen:
                continue
            seen.add(a.object_id)
            total += a.amount
        elif a.open:
            total += a.amount
    return total


def _counts_on(a: Attempt, day: str) -> bool:
    if a.first_ts[:10] > day:
        return False
    return a.open or a.last_ts[:10] >= day


def find(attempts: list[Attempt], key: str) -> Attempt | None:
    hits = [a for a in attempts if a.key == key]
    return hits[-1] if hits else None
