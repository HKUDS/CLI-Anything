"""Write attempts and the one rule that guards them.

Same model as cli-anything-stripe (harnesses don't import each other).

The audit log is a list of rows. An attempt is all rows that share one
idempotency key. Its state is the state of its latest row:

    pending  written before the call. Porkbun may or may not have done it.
    unknown  network error, 5xx, non-JSON reply. Porkbun may have done it.
    ok       Porkbun did it.
    failed   Porkbun rejected it with a structured error. Nothing happened.

pending and unknown are "open": the outcome is not known.

Rule: every write gets a new random key and is sent once. While any attempt
in the same mode (sandbox/live) is open, every write in that mode is refused
until a human checks Porkbun and runs `audit resolve`. The CLI never retries
or replays a write by itself.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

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
    action: str | None
    mode: str | None
    first_ts: str
    state: str
    amount: int = 0               # cents sent as "cost"
    object_id: str | None = None  # Porkbun order id
    last: dict | None = None

    @property
    def open(self) -> bool:
        return self.state in OPEN


def load(rows: list[dict]) -> list[Attempt]:
    """Group audit rows into attempts, oldest first. A row with no key is
    its own attempt ("row-N"): it still blocks and counts toward caps."""
    by: dict[str, Attempt] = {}
    for i, r in enumerate(rows):
        key = r.get("idempotency_key") or f"row-{i}"
        a = by.get(key)
        if a is None:
            a = by[key] = Attempt(key=key, action=r.get("action"), mode=r.get("mode"),
                                  first_ts=r.get("ts", ""), state="pending")
        a.state = _state(r)
        a.amount = max(a.amount, int(r.get("cost") or 0))
        a.object_id = r.get("order_id") or a.object_id
        a.last = r
    return list(by.values())


@dataclass(frozen=True)
class Decision:
    send: bool
    key: str | None = None       # idempotency key to send
    reason: str | None = None    # why it was refused
    resolve: str | None = None   # attempt the user must settle with `audit resolve`


def decide(attempts: list[Attempt], mode: str) -> Decision:
    open_ = [a for a in attempts if a.open and a.mode == mode]
    if open_:
        a = open_[0]
        what = f"{a.action} {a.last.get('domain')}" if a.last and a.last.get("domain") else a.action
        more = f" ({len(open_) - 1} more after it)" if len(open_) > 1 else ""
        return Decision(
            send=False, resolve=a.key,
            reason=(f"An earlier {what} in {mode} mode has no known outcome "
                    f"(key {a.key}, since {a.first_ts}){more}. No {mode} write is sent "
                    "until it is settled. Check Porkbun (`domain list` or the account), "
                    f"then run `audit resolve --key {a.key} --outcome ok|failed`."))
    return Decision(send=True, key=new_key())


def spend_total(attempts: list[Attempt], mode: str, day: str, actions) -> int:
    """Purchases sent on `day` that count against its cap, in cents.
    ok and open (Porkbun may have charged) count; failed doesn't."""
    return sum(a.amount for a in attempts
               if a.action in actions and a.mode == mode
               and a.first_ts[:10] == day and a.state != "failed")


def find(attempts: list[Attempt], key: str) -> Attempt | None:
    return next((a for a in attempts if a.key == key), None)
