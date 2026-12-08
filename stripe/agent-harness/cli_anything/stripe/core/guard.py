"""Safety checks for commands that touch money.

- Live keys need an explicit --live flag.
- Refunds respect per-refund and per-day caps from config.json.
  In live mode a refund with no cap configured for its currency is refused.
- Every executed write lands in an append-only JSONL audit log.
- spend_lock() serializes cap check + API call + audit write, so two
  commands running at once can't both pass the daily cap.
- Whether a write may be sent, its key, and what counts against the daily
  cap come from core/attempts.py, read from the audit log.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from cli_anything.stripe.core import attempts as att
from cli_anything.stripe.core.attempts import new_key  # noqa: F401  (re-export)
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
        if not isinstance(raw, dict):
            raise ValueError(f"{path} must be a JSON object, got {type(raw).__name__}.")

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
        if not all(isinstance(r, dict) for r in rows):
            raise ValueError(f"{self.path} has a line that is not a JSON object. Fix or move the file.")
        return rows[-limit:] if limit else rows

    def attempts(self) -> list:
        return att.load(self.read())

    def refunded_today(self, currency: str, mode: str) -> int:
        """Today's refunds for the cap. Rules in attempts.refund_total."""
        return att.refund_total(self.attempts(), currency, mode, _today())


def request_id(method: str, path: str, params: dict) -> str:
    """Hash of a request, logged so audit rows can be matched to commands."""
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
