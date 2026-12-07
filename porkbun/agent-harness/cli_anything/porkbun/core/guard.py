"""Safety checks for commands that spend money on Porkbun.

- Live keys need --live. Sandbox keys (pk1_sb_) run free.
- Purchases (register, renew) respect max_order_cents and
  daily_spend_cap_cents from config.json. Live purchases with either
  cap unset are refused.
- Every executed write lands in an append-only JSONL audit log.
- Which Idempotency-Key a write sends, and what counts against the daily
  cap, is decided in core/attempts.py from the audit log.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from cli_anything.porkbun.core import attempts as att
from cli_anything.porkbun.core.attempts import KEY_TTL_HOURS, new_key  # noqa: F401  (re-export)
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

    def attempts(self) -> list:
        return att.load(self.read())

    def spent_today(self, mode: str, exclude_key: str | None = None) -> int:
        """Today's spend for the cap. Rules in attempts.spend_total."""
        return att.spend_total(self.attempts(), mode, _today(), SPEND_ACTIONS, exclude_key)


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
