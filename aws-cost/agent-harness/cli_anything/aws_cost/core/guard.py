"""The only #791 spend source that costs money to read: AWS charges $0.01 per
Cost Explorer request, each page a request. This file keeps that bill small.

    ~/.cli-anything-aws-cost/            (CLI_ANYTHING_AWS_COST_HOME moves it)
      config.json      {"max_ce_requests_per_day": 20, "tag_key": "project"}
      requests.jsonl   one row per request, written BEFORE the request is sent
      cache/<YYYY-MM>-<hash of tag key>.json
      .lock            held across cache check, cap check, every page, cache write

Rules:
- Cache hit → no request. Complete month: cached forever. Open or estimated
  month: 6 hours. --refresh skips the cache.
- Before every page: requests sent today (UTC) from requests.jsonl < cap, else
  refused before the call. Mid-pagination refusal → error, no partial total,
  no cache write.
- Log row can't be written → nothing sent.
- requests.jsonl unreadable → refused (fail closed: a lost log would reset the cap).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEFAULT_CAP = 20
DEFAULT_TAG = "project"
OPEN_TTL = timedelta(hours=6)
USD_PER_REQUEST = "0.01"
TAG_KEY = re.compile(r"^[\w.:/=+@ -]{1,128}$")


class GuardError(RuntimeError):
    code = "guard"
    retryable = False


def home() -> Path:
    return Path(os.environ.get("CLI_ANYTHING_AWS_COST_HOME") or Path.home() / ".cli-anything-aws-cost")


@dataclass(frozen=True)
class Config:
    max_ce_requests_per_day: int = DEFAULT_CAP
    tag_key: str = DEFAULT_TAG

    @classmethod
    def load(cls, path: Path) -> "Config":
        if not path.is_file():
            return cls()
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"{path} must be a JSON object, got {type(raw).__name__}.")
        cap = raw.get("max_ce_requests_per_day", DEFAULT_CAP)
        if isinstance(cap, bool) or not isinstance(cap, int) or cap < 0:
            raise ValueError(f"max_ce_requests_per_day must be an int >= 0, got {cap!r}")
        tag = raw.get("tag_key", DEFAULT_TAG)
        if not isinstance(tag, str) or not TAG_KEY.match(tag):
            raise ValueError(f"tag_key {tag!r} is not an AWS tag key")
        return cls(cap, tag)


@contextlib.contextmanager
def lock(path: Path):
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


class RequestLog:
    def __init__(self, path: Path):
        self.path = path

    def rows(self) -> list[dict]:
        if not self.path.is_file():
            return []
        out = []
        for n, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                datetime.fromisoformat(row["ts"])
            except (ValueError, KeyError, TypeError):
                raise GuardError(f"{self.path} line {n} is unreadable. Fix or move the file; "
                                 "until then no Cost Explorer request is sent.") from None
            out.append(row)
        return out

    def today(self, now: datetime) -> int:
        day = now.astimezone(timezone.utc).date()
        return sum(1 for r in self.rows()
                   if datetime.fromisoformat(r["ts"]).astimezone(timezone.utc).date() == day)

    def append(self, row: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            os.fsync(fh.fileno())


class Cache:
    """One entry per (month, account, tag key). The account is in the key so
    a profile switch never serves another account's totals."""

    def __init__(self, directory: Path):
        self.dir = directory

    def path(self, month: str, account: str, tag_key: str) -> Path:
        h = hashlib.sha256(f"{account}\0{tag_key}".encode()).hexdigest()[:12]
        return self.dir / f"{month}-{h}.json"

    def get(self, month: str, account: str, tag_key: str, now: datetime) -> dict | None:
        p = self.path(month, account, tag_key)
        if not p.is_file():
            return None
        try:
            c = json.loads(p.read_text(encoding="utf-8"))
            fetched = datetime.fromisoformat(c["fetched_at"])
            final, result = bool(c["final"]), c["result"]
        except (ValueError, KeyError, TypeError):
            return None  # unreadable cache = miss, refetch under the cap
        if c.get("tag_key") != tag_key or c.get("account") != account or not isinstance(result, dict):
            return None
        if not final and now - fetched >= OPEN_TTL:
            return None
        return {**result, "cache": {"hit": True, "fetched_at": c["fetched_at"], "final": final}}

    def put(self, month: str, account: str, tag_key: str, result: dict, final: bool, now: datetime) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        p = self.path(month, account, tag_key)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"fetched_at": now.isoformat(timespec="seconds"), "final": final,
                                   "account": account, "tag_key": tag_key, "result": result}),
                       encoding="utf-8")
        tmp.replace(p)
