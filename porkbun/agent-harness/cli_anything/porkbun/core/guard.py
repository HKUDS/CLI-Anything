"""Safety checks for commands that spend money on Porkbun.

- Live keys need --live. Sandbox keys (pk1_sb_) run free.
- Purchases (register, renew) respect max_order_cents and
  daily_spend_cap_cents from config.json. Live purchases with either
  cap unset are refused.
- Every executed write lands in an append-only JSONL audit log.
- Each new write gets a random Idempotency-Key. A retry of a purchase with
  no known outcome reuses that attempt's key and body (open_attempt).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from cli_anything.porkbun.core.money import fmt_cents

CONFIG_HINT = "~/.cli-anything-porkbun/config.json"
SPEND_ACTIONS = {"domain.register", "domain.renew"}
SECRET_FIELDS = {"apikey", "secretapikey"}


class GuardError(RuntimeError):
    pass


def key_mode(api_key: str) -> str:
    return "sandbox" if api_key.startswith("pk1_sb_") else "live"


def check_mode(api_key: str, live_flag: bool) -> str:
    mode = key_mode(api_key)
    if mode == "live" and not live_flag:
        raise GuardError(
            "PORKBUN_API_KEY is a live key. Purchases charge real money. "
            "Pass --live to confirm you mean it."
        )
    if mode == "sandbox" and live_flag:
        raise GuardError("--live was passed but PORKBUN_API_KEY is a sandbox key (pk1_sb_).")
    return mode


@dataclass(frozen=True)
class GuardConfig:
    max_order_cents: int | None = None
    daily_spend_cap_cents: int | None = None

    @classmethod
    def load(cls, path: Path) -> "GuardConfig":
        path = Path(path)
        if not path.is_file():
            return cls(None, None)
        raw = json.loads(path.read_text(encoding="utf-8"))

        def as_int(v):
            return None if v is None else int(v)

        return cls(as_int(raw.get("max_order_cents")), as_int(raw.get("daily_spend_cap_cents")))


def check_spend(cfg: GuardConfig, mode: str, cost: int, spent_today: int) -> None:
    per, daily = cfg.max_order_cents, cfg.daily_spend_cap_cents
    if mode == "live" and (per is None or daily is None):
        raise GuardError(
            f"Live purchases need max_order_cents and daily_spend_cap_cents in {CONFIG_HINT}, "
            'e.g. {"max_order_cents": 2000, "daily_spend_cap_cents": 5000}.'
        )
    if per is not None and cost > per:
        raise GuardError(f"Order {fmt_cents(cost)} is over max_order_cents {fmt_cents(per)}.")
    if daily is not None and spent_today + cost > daily:
        raise GuardError(
            f"Order {fmt_cents(cost)} would bring today's spend to "
            f"{fmt_cents(spent_today + cost)}, over daily_spend_cap_cents {fmt_cents(daily)}."
        )


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def new_key() -> str:
    """Fresh key for a new write. Random, so two purchases the user meant as
    separate (e.g. renew twice) never collide in Porkbun's 24h replay store."""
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
        rows = [json.loads(x) for x in self.path.read_text(encoding="utf-8").splitlines() if x.strip()]
        return rows[-limit:] if limit else rows

    def spent_today(self, mode: str, exclude_key: str | None = None) -> int:
        """Today's spend for the daily cap.

        Rows are read in order, grouped by (idempotency key, request_id):
        - "pending" (written before the buy call) and "unknown" (network
          error, 5xx) reserve their cost. Porkbun may have charged.
        - A later "failed" row for the same key drops the reservation.
        - A later ok row settles it: max(its cost, reserved cost), once per
          order id.
        - exclude_key: the open attempt a retry is about to replay. Its
          reservation is not counted, since the retry adds the same cost.
        """
        today = _today()
        rows = [r for r in self.read()
                if r.get("action") in SPEND_ACTIONS and r.get("mode") == mode
                and str(r.get("ts", "")).startswith(today)]
        total, orders, reserved = 0, set(), {}
        for r in rows:
            # Settle by key AND request: a row for another request that reused
            # the key says nothing about this one.
            key = (r.get("idempotency_key"), r.get("request_id"))
            cost = int(r.get("cost") or 0)
            if exclude_key is not None and key[0] == exclude_key:
                continue  # the purchase about to be sent replays this key
            if r.get("ok"):
                held = reserved.pop(key, 0)
                oid = r.get("order_id")
                if oid is not None and oid in orders:
                    continue
                orders.add(oid)
                total += max(cost, held)
            elif r.get("outcome") in ("pending", "unknown"):
                reserved[key] = max(reserved.get(key, 0), cost)
            elif r.get("outcome") == "failed":
                reserved.pop(key, None)
        return total + sum(reserved.values())

    def open_attempt(self, request_id: str, mode: str) -> dict | None:
        """Newest unsettled attempt (pending/unknown, any day) of this order.

        Returns {"key", "ts", "row"}: ts = first row with that key, row = its
        latest row (holds the cost that was sent). None when all settled.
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

    def last_row(self, key: str) -> dict | None:
        rows = [r for r in self.read() if r.get("idempotency_key") == key]
        return rows[-1] if rows else None


# Porkbun stores an Idempotency-Key response for 24 hours (API spec). After
# that a retry is a new order, so older open attempts are not replayed.
KEY_TTL_HOURS = 23


def is_stale(ts: str, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    return (now - datetime.fromisoformat(ts)).total_seconds() > KEY_TTL_HOURS * 3600


def request_id(path: str, body: dict) -> str:
    """Day-free, cost-free hash of a purchase. Links retries of the same order
    even when a later quote has a different price."""
    clean = {k: v for k, v in body.items() if k not in SECRET_FIELDS | {"cost", "dryRun"}}
    payload = json.dumps([path, clean], sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()[:32]


@contextlib.contextmanager
def spend_lock(path: Path):
    """Exclusive lock on a file. Held across cap check, API call, audit write,
    so two purchases at once can't both pass daily_spend_cap."""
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
