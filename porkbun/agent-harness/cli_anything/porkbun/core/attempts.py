"""Write attempts: one state model for every rule about keys, retries and caps.

Same model as cli-anything-stripe (harnesses don't import each other).

The audit log is a list of rows. An attempt is all rows that share one
idempotency key and one request_id. Its state is the state of its latest row:

    pending  written before the call. Porkbun may or may not have done it.
    unknown  network error, 5xx, non-JSON reply. Porkbun may have done it.
    ok       Porkbun did it.
    failed   Porkbun rejected it with a structured error. Nothing happened.

pending and unknown are "open": the outcome is not known. An attempt whose
first row is older than KEY_TTL_HOURS is "expired": Porkbun keeps an
Idempotency-Key response for 24h, so resending it later could be a new order.

Each attempt has a scope: its action and domain ("domain.renew:x.com").
Retries of one purchase with other params (another --years, or a row written
before request_id existed) are different requests in the same scope.

decide() is the only place that picks the key for a write. One rule covers
every write, purchase or not: never send a call while any attempt in the
same scope has an unknown outcome, unless it replays that attempt's own live
key (same body, same cost: the replayed attempt is in Decision.attempt).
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
    last_ts: str = ""             # ts of its latest row (when it settled)
    amount: int = 0               # cents sent as "cost"
    object_id: str | None = None  # Porkbun order id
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
        key = r.get("idempotency_key") or f"row-{i}"
        k = (key, r.get("request_id"))
        a = by.get(k)
        if a is None:
            a = by[k] = Attempt(key=key, request_id=r.get("request_id"), scope=scope_of(r),
                                action=r.get("action"),
                                mode=r.get("mode"), first_ts=r.get("ts", ""), state="pending")
        a.state = _state(r)
        a.last_ts = r.get("ts", "") or a.last_ts
        a.amount = max(a.amount, int(r.get("cost") or 0))
        a.object_id = r.get("order_id") or a.object_id
        a.last = r
    return list(by.values())


def scope_of(row: dict) -> str | None:
    """What a write changes. Every audit row, old or new, has action + domain."""
    if row.get("action") and row.get("domain"):
        return f"{row['action']}:{str(row['domain']).lower()}"
    return row.get("request_id")


@dataclass(frozen=True)
class Decision:
    send: bool
    key: str | None = None       # idempotency key to send
    replay: bool = False         # key belongs to an earlier attempt of this request
    attempt: Attempt | None = None  # the attempt replayed: resend its body and cost
    reason: str | None = None    # why it was refused
    resolve: str | None = None   # attempt the user must settle with `audit resolve`


def _refuse(reason: str, resolve: str | None = None) -> Decision:
    return Decision(send=False, reason=reason, resolve=resolve)


def decide(attempts: list[Attempt], request_id: str, mode: str,
           now: datetime | None = None, scope: str | None = None) -> Decision:
    now = now or datetime.now(timezone.utc)
    scope = scope or request_id
    in_scope = [a for a in attempts if a.mode == mode and (a.scope == scope or a.request_id == request_id)]
    mine = [a for a in in_scope if a.request_id == request_id]
    open_ = [a for a in mine if a.open]
    stale = [a for a in in_scope if a.open and a.expired(now)]
    sibling = [a for a in in_scope if a.open and a.request_id != request_id]
    if sibling and not stale:
        a = sibling[-1]
        why = ("logged before request ids existed" if a.request_id is None
               else "with different params")
        return _refuse(
            f"An earlier {a.action} for {scope} has no known outcome (key {a.key}, since "
            f"{a.first_ts}), {why}. Sending this one too could buy twice. Check Porkbun "
            f"(`domain list` or the account), then run `audit resolve --key {a.key} "
            "--outcome ok|failed`.", resolve=a.key)
    if stale:
        a = stale[-1]
        return _refuse(
            f"An earlier {a.action} for {scope} has no known outcome since "
            f"{a.first_ts} (key {a.key}), over {KEY_TTL_HOURS}h ago. Porkbun may have dropped "
            "that key, so any retry could do it twice. Check Porkbun (`domain list` or the "
            f"account), then run `audit resolve --key {a.key} --outcome ok|failed`.", resolve=a.key)

    if len(open_) > 1:
        a = open_[0]
        return _refuse(
            f"{len(open_)} earlier attempts of this {a.action} have no known outcome "
            f"(keys {', '.join(x.key for x in open_)}). Check Porkbun (`domain list` or the "
            f"account) and settle them with `audit resolve --key {a.key} --outcome ok|failed`.",
            resolve=a.key)
    if open_:
        a = open_[0]
        if any(x.key == a.key and x.request_id != request_id for x in attempts):
            return _refuse(
                f"Key {a.key} of the open {a.action} was also used for a different request, "
                "so a replay is not safe. Check Porkbun (`domain list` or the account), then "
                f"run `audit resolve --key {a.key} --outcome ok|failed`.", resolve=a.key)
        return Decision(send=True, key=a.key, replay=True, attempt=a)
    return Decision(send=True, key=new_key())


def spend_total(attempts: list[Attempt], mode: str, day: str, actions,
                exclude_key: str | None = None) -> int:
    """Purchases that count against today's cap, in cents.

    Days: we don't know which send Porkbun charged on (the first, or a
    replay days later), so an attempt counts on every day it could have:
    from the day it started to the day it settled; while open, every day
    from its start on. Counting one charge on two days only tightens the cap.

    open → its cost is reserved (Porkbun may have charged). ok → its cost,
    once per order id. failed → nothing. exclude_key: the attempt the next
    call replays; the caller adds that cost itself.
    """
    total, seen = 0, set()
    for a in attempts:
        if a.action not in actions or a.mode != mode or a.key == exclude_key:
            continue
        if not _counts_on(a, day):
            continue
        if a.state == "ok":
            if a.object_id is not None and a.object_id in seen:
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
