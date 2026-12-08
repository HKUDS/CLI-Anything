"""Budget guard for Hetzner. No sandbox exists, so every create is real money.

`server create` is refused until both limits are set in
~/.cli-anything-hetzner/config.json (project currency, gross):

    {"max_server_monthly": "10.00", "monthly_budget": "50.00"}

monthly_budget caps the whole fleet: current servers' monthly price plus
the new one. Root passwords go to 0600 files, never stdout or the audit log.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

CONFIG_HINT = "~/.cli-anything-hetzner/config.json"
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,62}$")


class GuardError(RuntimeError):
    pass


@dataclass(frozen=True)
class Budget:
    max_server_monthly: Decimal | None = None
    monthly_budget: Decimal | None = None

    @classmethod
    def load(cls, path: Path) -> "Budget":
        path = Path(path)
        if not path.is_file():
            return cls(None, None)
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"{path} must be a JSON object, got {type(raw).__name__}.")

        def dec(name):
            v = raw.get(name)
            if v is None:
                return None
            try:
                d = Decimal(str(v))
            except InvalidOperation:
                d = None
            # Infinity would switch the guard off, NaN can't be compared: refuse both.
            if d is None or not d.is_finite() or d < 0:
                raise ValueError(f"{name} in {CONFIG_HINT} must be a number >= 0, got {v!r}.")
            return d

        return cls(dec("max_server_monthly"), dec("monthly_budget"))


def check_create(budget: Budget, new_monthly: Decimal, fleet_monthly: Decimal,
                 max_monthly_flag: Decimal | None) -> None:
    if budget.max_server_monthly is None or budget.monthly_budget is None:
        raise GuardError(
            f"Hetzner has no sandbox: every server costs real money. Set max_server_monthly "
            f"and monthly_budget in {CONFIG_HINT} first, "
            'e.g. {"max_server_monthly": "10.00", "monthly_budget": "50.00"}.'
        )
    if new_monthly > budget.max_server_monthly:
        raise GuardError(f"Server costs {new_monthly:.2f}/month, over max_server_monthly "
                         f"{budget.max_server_monthly:.2f}.")
    if max_monthly_flag is not None and new_monthly > max_monthly_flag:
        raise GuardError(f"Server costs {new_monthly:.2f}/month, over --max-monthly "
                         f"{max_monthly_flag:.2f}.")
    if fleet_monthly + new_monthly > budget.monthly_budget:
        raise GuardError(
            f"Fleet would cost {fleet_monthly + new_monthly:.2f}/month "
            f"({fleet_monthly:.2f} now + {new_monthly:.2f}), over monthly_budget "
            f"{budget.monthly_budget:.2f}."
        )


def outcome(e: Exception) -> str:
    """failed = Hetzner answered with an error below 500: nothing was done.
    unknown = network error, 5xx, unreadable reply, anything else: it may
    have been done. Check `server list` before retrying."""
    status = getattr(e, "status", None)
    code = getattr(e, "code", None)
    if code and code not in ("network", "bad_response") and status is not None and 400 <= status < 500:
        return "failed"
    return "unknown"


@contextlib.contextmanager
def write_lock(path: Path):
    """Exclusive lock on a file. Held from reading the fleet to logging the
    create, so two creates at once can't both pass monthly_budget."""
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
        if not all(isinstance(r, dict) for r in rows):
            raise ValueError(f"{self.path} has a line that is not a JSON object. Fix or move the file.")
        return rows[-limit:] if limit else rows


def check_secret_dir(home: Path, server_name: str) -> Path:
    """Preflight for save_secret. Run before a create that returns a root
    password: Hetzner shows it once, so a failed save after the create loses it.
    Windows: os.chmod sets no per-user ACL, so the file can't be made private."""
    if os.name == "nt":
        raise GuardError("On Windows this CLI can't make the root password file private "
                         "(chmod sets no per-user ACL). Pass --ssh-key so no password is needed.")
    if not SAFE_NAME.match(server_name) or ".." in server_name:
        raise ValueError(f"Unsafe server name for a file path: {server_name!r}")
    d = Path(home) / "secrets"
    try:
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
        probe = d / f".probe-{os.getpid()}"
        fd = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.close(fd)
        probe.unlink()
    except OSError as e:
        raise GuardError(f"Can't write the root password file in {d}: {e}. "
                         "Fix the folder, or pass --ssh-key so no password is needed.") from e
    return d


def save_secret(home: Path, server_name: str, value: str) -> Path:
    if not SAFE_NAME.match(server_name) or ".." in server_name:
        raise ValueError(f"Unsafe server name for a file path: {server_name!r}")
    d = Path(home) / "secrets"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    path = d / f"{server_name}.root_password"
    # O_NOFOLLOW: never write the password through a symlink planted at that path.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    # A file that already existed keeps its old mode: make it 0600 before writing.
    if hasattr(os, "fchmod"):
        os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(value + "\n")
    os.chmod(path, 0o600)
    return path
