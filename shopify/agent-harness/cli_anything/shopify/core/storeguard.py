"""Money rules for #791 storefront harnesses (shopify, woocommerce, medusa).
Same file in each. No imports between harness packages.

Mode. None of these stores has a key-based sandbox, so mode comes from you:
a store listed in config `test_stores` is "test", any other is "live".
Live writes need --live. Live refunds need caps for their currency.

Audit log (audit.jsonl). An attempt = rows sharing one key. State = latest row:
    pending  written before the call. The store may or may not have done it.
    unknown  network error, 5xx, crash. Same.
    ok       done.     failed   refused (4xx / userErrors). Nothing happened.
Rule: every write gets a new random key and is sent once. While any attempt in
the same mode is open (pending/unknown), every write in that mode is refused
until a human checks the store and runs `audit resolve`. Never retried by the CLI.

Caps (config.json, decimal strings per currency, upper case):
    {"test_stores": ["dev-shop.myshopify.com"],
     "max_refund": {"USD": "50.00"}, "daily_refund_cap": {"USD": "200.00"}}
Daily = refunds first sent this UTC day, open and ok count, failed doesn't.
"""

from __future__ import annotations

import contextlib
import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

OPEN = ("pending", "unknown")


class GuardError(RuntimeError):
    code = "guard"
    retryable = False


def money(value, what: str) -> Decimal:
    """User or config amount → Decimal > 0, finite, at most 3 dp."""
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{what} {value!r} is not a number") from None
    if not d.is_finite() or d <= 0 or d.as_tuple().exponent < -3:
        raise ValueError(f"{what} must be > 0 with at most 3 decimals, got {value!r}")
    return d


@dataclass(frozen=True)
class Config:
    test_stores: tuple = ()
    max_refund: dict = field(default_factory=dict)
    daily_refund_cap: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "Config":
        if not path.is_file():
            return cls()
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"{path} must be a JSON object, got {type(raw).__name__}.")
        stores = raw.get("test_stores", [])
        if not isinstance(stores, list) or not all(isinstance(s, str) and s for s in stores):
            raise ValueError("test_stores must be a list of store names")

        def caps(name):
            d = raw.get(name) or {}
            if not isinstance(d, dict):
                raise ValueError(f"{name} must be an object of CURRENCY -> amount")
            return {str(k).upper(): money(v, f"{name}.{k}") for k, v in d.items()}

        return cls(tuple(s.lower() for s in stores), caps("max_refund"), caps("daily_refund_cap"))

    def mode(self, store: str) -> str:
        return "test" if store.lower() in self.test_stores else "live"


def check_mode(cfg: Config, store: str, live_flag: bool) -> str:
    mode = cfg.mode(store)
    if mode == "live" and not live_flag:
        raise GuardError(f"{store} is not in test_stores in config.json, so it is a live store. "
                         "Real orders and money. Pass --live to confirm you mean it.")
    if mode == "test" and live_flag:
        raise GuardError(f"--live was passed but {store} is listed in test_stores.")
    return mode


def check_refund(cfg: Config, mode: str, amount: Decimal, currency: str, refunded_today: Decimal) -> None:
    cur = currency.upper()
    per, daily = cfg.max_refund.get(cur), cfg.daily_refund_cap.get(cur)
    if mode == "live" and (per is None or daily is None):
        raise GuardError(f"Live refunds need max_refund and daily_refund_cap for {cur} in config.json.")
    if per is not None and amount > per:
        raise GuardError(f"Refund {amount} {cur} is over max_refund {per} {cur}.")
    if daily is not None and refunded_today + amount > daily:
        raise GuardError(f"Refund {amount} {cur} would bring today's refunds to {refunded_today + amount} {cur}, "
                         f"over daily_refund_cap {daily} {cur}.")


@dataclass
class Attempt:
    key: str
    action: str | None
    mode: str | None
    first_ts: str
    state: str
    amount: Decimal = Decimal(0)
    currency: str | None = None
    last: dict | None = None

    @property
    def open(self) -> bool:
        return self.state in OPEN


def attempts(rows: list[dict]) -> list[Attempt]:
    by: dict = {}
    for i, r in enumerate(rows):
        key = r.get("key") or f"row-{i}"
        a = by.get(key)
        if a is None:
            a = by[key] = Attempt(key, r.get("action"), r.get("mode"), r.get("ts", ""), "pending")
        a.state = r.get("outcome") or "unknown"
        if r.get("amount") is not None:
            a.amount = max(a.amount, Decimal(str(r["amount"])))
        a.currency = (r.get("currency") or a.currency or "").upper() or None
        a.last = r
    return list(by.values())


def blocker(all_attempts: list[Attempt], mode: str) -> Attempt | None:
    return next((a for a in all_attempts if a.open and a.mode == mode), None)


def refunded_today(all_attempts: list[Attempt], mode: str, currency: str, day: str) -> Decimal:
    return sum((a.amount for a in all_attempts
                if a.action == "refund.create" and a.mode == mode and a.currency == currency.upper()
                and a.first_ts[:10] == day and a.state != "failed"), Decimal(0))


class Audit:
    def __init__(self, path: Path):
        self.path = path

    def rows(self) -> list[dict]:
        if not self.path.is_file():
            return []
        out = []
        for n, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            if line.strip():
                try:
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        raise ValueError
                    if row.get("amount") is not None and not Decimal(str(row["amount"])).is_finite():
                        raise ValueError
                    out.append(row)
                except (ValueError, InvalidOperation):
                    raise GuardError(f"{self.path} line {n} is unreadable. No write is sent until it is "
                                     "fixed: a lost row could hide an open attempt.") from None
        return out

    def append(self, row: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        row = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), **row}
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            os.fsync(fh.fileno())


def new_key() -> str:
    return str(uuid.uuid4())


@contextlib.contextmanager
def lock(path: Path):
    """Held across decide, cap check, call and audit rows: two writes at once
    can't both pass the open-attempt rule or the daily cap."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as fh:
        try:
            import fcntl
        except ImportError:  # Windows
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            return
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


class Outcome(Exception):
    """Raised by a write thunk to report how it ended without a reply body.
    state: failed (store refused, nothing happened) or unknown."""

    def __init__(self, state: str, message: str, code: str | None = None, retryable: bool = False):
        super().__init__(message)
        self.state, self.code, self.retryable = state, code, retryable


def send(audit: Audit, mode: str, action: str, details: dict, thunk, now: datetime, cfg: Config | None = None,
         refund: tuple | None = None):
    """The one write path. Under the lock: refuse if an attempt in this mode is
    open, check refund caps, write `pending`, call thunk(key), write the outcome.
    thunk returns a result dict (ok) or raises Outcome. Any other exception →
    unknown (the store may have done it). Returns (result, key)."""
    with lock(audit.path.with_suffix(".lock")):
        all_ = attempts(audit.rows())
        b = blocker(all_, mode)
        if b is not None:
            raise GuardError(f"An earlier {b.action} in {mode} mode has no known outcome (key {b.key}, "
                             f"since {b.first_ts}). No {mode} write is sent until it is settled. Check the "
                             f"store, then run `audit resolve --key {b.key} --outcome ok|failed`.")
        if refund is not None:
            amount, currency = refund
            check_refund(cfg, mode, amount, currency,
                         refunded_today(all_, mode, currency, now.strftime("%Y-%m-%d")))
        key = new_key()
        base = {"key": key, "action": action, "mode": mode, **details}
        audit.append({**base, "outcome": "pending"})
        try:
            result = thunk(key)
        except Outcome as e:
            audit.append({**base, "outcome": e.state, "error": str(e)})
            err = GuardError(str(e)) if e.state == "failed" else RuntimeError(
                f"{e} Outcome unknown: the store may have done it. Check, then run "
                f"`audit resolve --key {key} --outcome ok|failed`. Every {mode} write is refused until then.")
            err.code, err.retryable = e.code, False
            raise err from None
        except Exception as e:  # crash mid-call: may have happened
            audit.append({**base, "outcome": "unknown", "error": type(e).__name__})
            raise
        audit.append({**base, "outcome": "ok", **{k: v for k, v in (result or {}).items()
                                                   if k in ("id", "amount", "currency")}})
        return result, key


def resolve(audit: Audit, key: str, outcome: str, object_id: str | None) -> dict:
    if outcome not in ("ok", "failed"):
        raise ValueError("--outcome must be ok or failed")
    with lock(audit.path.with_suffix(".lock")):
        a = next((x for x in attempts(audit.rows()) if x.key == key), None)
        if a is None:
            raise ValueError(f"No attempt with key {key}. See `audit list`.")
        if not a.open:
            raise ValueError(f"Attempt {key} is already {a.state}.")
        row = {"key": key, "action": a.action, "mode": a.mode, "outcome": outcome, "resolved": True,
               "amount": str(a.amount) if a.amount else None, "currency": a.currency}
        if object_id:
            row["id"] = object_id
        audit.append(row)
        return row
