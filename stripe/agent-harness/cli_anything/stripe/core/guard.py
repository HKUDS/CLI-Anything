"""Safety checks for commands that touch money.

- Live keys need an explicit --live flag.
- Refunds respect per-refund and per-day caps from config.json.
  In live mode a refund with no cap configured for its currency is refused.
- Every executed write lands in an append-only JSONL audit log.
- spend_lock() serializes cap check + API call + audit write, so two
  commands running at once can't both pass the daily cap.
- POSTs carry a deterministic idempotency key, so an agent that retries
  the same command on the same day does not create a second object.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from cli_anything.stripe.core.money import format_minor

CONFIG_HINT = "~/.cli-anything-stripe/config.json"


class GuardError(RuntimeError):
    pass


def key_mode(key: str) -> str:
    for prefix in ("sk_test_", "rk_test_"):
        if key.startswith(prefix):
            return "test"
    for prefix in ("sk_live_", "rk_live_"):
        if key.startswith(prefix):
            return "live"
    raise ValueError(
        "STRIPE_API_KEY must be a secret (sk_) or restricted (rk_) key. "
        "Publishable keys (pk_) cannot call these endpoints."
    )


def check_mode(key: str, live_flag: bool) -> str:
    mode = key_mode(key)
    if mode == "live" and not live_flag:
        raise GuardError(
            "STRIPE_API_KEY is a live key. Real money is at stake. "
            "Pass --live to confirm you mean it."
        )
    if mode == "test" and live_flag:
        raise GuardError("--live was passed but STRIPE_API_KEY is a test key.")
    return mode


@dataclass(frozen=True)
class GuardConfig:
    max_refund: dict[str, int] = field(default_factory=dict)
    daily_refund_cap: dict[str, int] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "GuardConfig":
        path = Path(path)
        if not path.is_file():
            return cls({}, {})
        raw = json.loads(path.read_text(encoding="utf-8"))

        def norm(d):
            return {str(k).lower(): int(v) for k, v in (d or {}).items()}

        return cls(norm(raw.get("max_refund")), norm(raw.get("daily_refund_cap")))


def check_refund(cfg: GuardConfig, mode: str, amount: int, currency: str,
                 spent_today: int) -> None:
    cur = currency.lower()
    per = cfg.max_refund.get(cur)
    daily = cfg.daily_refund_cap.get(cur)
    if mode == "live" and (per is None or daily is None):
        raise GuardError(
            f"Live refunds in {cur.upper()} need max_refund and daily_refund_cap "
            f"set for '{cur}' in {CONFIG_HINT} (amounts in minor units, "
            'e.g. {"max_refund": {"usd": 5000}, "daily_refund_cap": {"usd": 20000}}).'
        )
    if per is not None and amount > per:
        raise GuardError(
            f"Refund {format_minor(amount, cur)} is over max_refund "
            f"{format_minor(per, cur)}."
        )
    if daily is not None and spent_today + amount > daily:
        raise GuardError(
            f"Refund {format_minor(amount, cur)} would bring today's refunds to "
            f"{format_minor(spent_today + amount, cur)}, over daily_refund_cap "
            f"{format_minor(daily, cur)}."
        )


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def new_key() -> str:
    """Fresh idempotency key for a new write. Random, so two writes the user
    meant as separate never collide. A retry of an attempt with no known
    outcome reuses that attempt's key instead (see AuditLog.open_attempt)."""
    return "cli-" + uuid.uuid4().hex


class AuditLog:
    def __init__(self, path: Path):
        self.path = Path(path)

    def append(self, entry: dict) -> None:
        row = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), **entry}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, default=str) + "\n")

    def read(self, limit: int | None = None) -> list[dict]:
        if not self.path.is_file():
            return []
        rows = [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return rows[-limit:] if limit else rows

    def refunded_today(self, currency: str, mode: str, exclude_key: str | None = None) -> int:
        """Sum of today's refunds for the cap.

        Rows are read in order, grouped by (idempotency key, request_id):
        - "pending" (written before the POST) and "unknown" (network error,
          5xx) reserve their amount. Stripe may have refunded.
        - A later "failed" row (4xx) for the same key drops the reservation.
        - A later ok row settles it. It counts max(its amount, reserved
          amount) once per refund id, so an idempotent replay never counts
          twice and never counts less than the original attempt.
        - exclude_key: the key the next write will send. Its rows are left
          out (open or ok): Stripe replays that key, so the caller adds the
          amount once.
        """
        today = _today()
        rows = [r for r in self.read()
                if r.get("action") == "refund.create"
                and r.get("mode") == mode
                and str(r.get("currency", "")).lower() == currency.lower()
                and str(r.get("ts", "")).startswith(today)]
        total, seen_ids, reserved = 0, set(), {}
        for r in rows:
            # A settling row must match key AND request: a 4xx for a different
            # request that reused the key says nothing about this one.
            key = (r.get("idempotency_key"), r.get("request_id"))
            amount = int(r.get("amount") or 0)
            if exclude_key is not None and key[0] == exclude_key:
                continue  # the write about to be sent replays this key
            if r.get("ok"):
                held = reserved.pop(key, 0)
                if r.get("id") in seen_ids:
                    continue
                seen_ids.add(r.get("id"))
                total += max(amount, held)
            elif r.get("outcome") in ("pending", "unknown"):
                reserved[key] = max(reserved.get(key, 0), amount)
            elif r.get("outcome") == "failed":
                reserved.pop(key, None)
        return total + sum(reserved.values())

    def open_attempt(self, request_id: str, mode: str) -> dict | None:
        """Newest unsettled attempt (pending/unknown, any day) of this request.

        Returns {"key", "ts", "row"}: ts = first row with that key, row = its
        latest row. None when every attempt is settled.
        """
        open_: dict[str, dict] = {}
        for r in self.read():
            if r.get("request_id") != request_id or r.get("mode") != mode:
                continue
            key = r.get("idempotency_key")
            if r.get("ok") or r.get("outcome") == "failed":
                open_.pop(key, None)
            elif r.get("outcome") in ("pending", "unknown") and key:
                first = open_.pop(key, {}).get("ts", r.get("ts"))
                open_[key] = {"key": key, "ts": first, "row": r}  # newest last
        return next(reversed(open_.values()), None) if open_ else None

    def key_requests(self, key: str) -> set:
        """request_ids that already used this idempotency key."""
        return {r.get("request_id") for r in self.read() if r.get("idempotency_key") == key}

    def first_ts(self, key: str) -> str | None:
        """ts of the first row logged with this idempotency key."""
        return next((r.get("ts") for r in self.read() if r.get("idempotency_key") == key), None)

    def last_row(self, key: str) -> dict | None:
        """Latest row whose idempotency_key or audit_key is key."""
        rows = [r for r in self.read() if key in (r.get("idempotency_key"), r.get("audit_key"))]
        return rows[-1] if rows else None


# Stripe keeps idempotency keys at least 24h, then may prune them. A retry
# with a pruned key is a new request, so older open attempts are not replayed.
KEY_TTL_HOURS = 23


def is_stale(ts: str, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    return (now - datetime.fromisoformat(ts)).total_seconds() > KEY_TTL_HOURS * 3600


def request_id(method: str, path: str, params: dict) -> str:
    """Day-free hash of a request. Links retries of the same write."""
    payload = json.dumps([method.upper(), path, params], sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()[:32]


@contextlib.contextmanager
def spend_lock(path: Path):
    """Exclusive lock on a file. Held across cap check, API call, audit write."""
    path = Path(path)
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
