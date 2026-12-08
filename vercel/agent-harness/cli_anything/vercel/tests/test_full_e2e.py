"""E2E tests for cli-anything-vercel.

TestCLISubprocess: the installed command, no key, no network.
TestLive: real API. Skipped unless VERCEL_TOKEN is set. Team from VERCEL_TEAM_ID. Read-only: two GET calls.
"""

import json
import os
import subprocess
import sys

import pytest


def _resolve_cli(name, module):
    """Installed command, else python -m for dev. CLI_ANYTHING_FORCE_INSTALLED=1 requires installed."""
    import shutil

    path = shutil.which(name)
    if path:
        print(f"[_resolve_cli] Using installed command: {path}")
        return [path]
    if os.environ.get("CLI_ANYTHING_FORCE_INSTALLED", "").strip() == "1":
        raise RuntimeError(f"{name} not found in PATH. Install with: pip install -e .")
    print(f"[_resolve_cli] Falling back to: {sys.executable} -m {module}")
    return [sys.executable, "-m", module]


CLI_BASE = _resolve_cli("cli-anything-vercel", "cli_anything.vercel")


def _last_month():
    from datetime import date, timedelta

    return (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def _run(args, env=None):
    return subprocess.run(CLI_BASE + args, capture_output=True, text=True, env=env, timeout=180)


def _no_key_env(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ('VERCEL_TOKEN', 'VERCEL_TEAM_ID',)}
    env["HOME"] = str(tmp_path)
    return env


class TestCLISubprocess:
    def test_help_lists_groups(self):
        r = _run(["--help"])
        assert r.returncode == 0 and "spend" in r.stdout and "status" in r.stdout

    def test_missing_credentials_is_json_error(self, tmp_path):
        r = _run(["--json", "spend", "month"], env=_no_key_env(tmp_path))
        out = json.loads(r.stdout)
        assert r.returncode == 1 and out["error"] and "Traceback" not in r.stderr

    def test_bad_month_is_json_error(self, tmp_path):
        r = _run(["--json", "spend", "month", "--month", "2026-13"], env=_no_key_env(tmp_path))
        assert r.returncode == 1 and "YYYY-MM" in json.loads(r.stdout)["error"]

@pytest.mark.skipif(not os.environ.get("VERCEL_TOKEN"), reason="VERCEL_TOKEN not set")
class TestLive:
    def test_status(self):
        r = _run(["--json", "status"])
        print(r.stdout)
        assert r.returncode == 0, r.stdout + r.stderr

    def test_spend_last_month_total_is_sum(self):
        r = _run(["--json", "spend", "month", "--month", _last_month()])
        print(r.stdout)
        assert r.returncode == 0, r.stdout + r.stderr
        out = json.loads(r.stdout)
        from decimal import Decimal
        assert sum(Decimal(x["amount"]) for x in out["lines"]) == Decimal(out["total"])
        assert len({(x["item"], x["project"]) for x in out["lines"]}) == len(out["lines"])
