"""E2E tests for cli-anything-aws-cost.

TestCLISubprocess: the installed command, no key, no network.
TestLive: real API. Skipped unless CLI_ANYTHING_AWS_COST_LIVE is set. Set CLI_ANYTHING_AWS_COST_LIVE=1 with AWS credentials. Costs at most $0.02: one Cost Explorer request per page, cached.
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


CLI_BASE = _resolve_cli("cli-anything-aws-cost", "cli_anything.aws_cost")


def _last_month():
    from datetime import date, timedelta

    return (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def _run(args, env=None):
    return subprocess.run(CLI_BASE + args, capture_output=True, text=True, env=env, timeout=180)


def _no_key_env(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ('AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_SESSION_TOKEN', 'AWS_PROFILE', 'AWS_CONFIG_FILE', 'AWS_SHARED_CREDENTIALS_FILE',)}
    env["CLI_ANYTHING_AWS_COST_HOME"] = str(tmp_path)
    # No real credentials can leak in: no ~/.aws, no instance metadata.
    env["HOME"] = str(tmp_path)
    env["AWS_CONFIG_FILE"] = str(tmp_path / "no-config")
    env["AWS_SHARED_CREDENTIALS_FILE"] = str(tmp_path / "no-credentials")
    env["AWS_EC2_METADATA_DISABLED"] = "true"
    env.pop("AWS_CONTAINER_CREDENTIALS_RELATIVE_URI", None)
    env.pop("AWS_CONTAINER_CREDENTIALS_FULL_URI", None)
    env.pop("AWS_WEB_IDENTITY_TOKEN_FILE", None)
    return env


class TestCLISubprocess:
    def test_help_lists_groups(self):
        r = _run(["--help"])
        assert r.returncode == 0 and "spend" in r.stdout and "status" in r.stdout

    def test_missing_credentials_is_json_error(self, tmp_path):
        r = _run(["--json", "spend", "month"], env=_no_key_env(tmp_path))
        out = json.loads(r.stdout)
        assert r.returncode == 1 and out["code"] == "no_credentials" and "Traceback" not in r.stderr

    def test_bad_month_is_json_error(self, tmp_path):
        r = _run(["--json", "spend", "month", "--month", "2026-13"], env=_no_key_env(tmp_path))
        assert r.returncode == 1 and "YYYY-MM" in json.loads(r.stdout)["error"]

    def test_dry_run_without_credentials_logs_nothing(self, tmp_path):
        # The cache is per account, so even a dry run asks STS (free) who you are.
        r = _run(["--json", "spend", "month", "--month", "2026-01", "--dry-run"], env=_no_key_env(tmp_path))
        out = json.loads(r.stdout)
        assert r.returncode == 1 and out["code"] == "no_credentials"
        assert not (tmp_path / "home" / "requests.jsonl").exists() and not list(tmp_path.rglob("requests.jsonl"))


@pytest.mark.skipif(not os.environ.get("CLI_ANYTHING_AWS_COST_LIVE"), reason="CLI_ANYTHING_AWS_COST_LIVE not set")
class TestLive:
    def test_status(self):
        r = _run(["--json", "status"])
        print(r.stdout)
        assert r.returncode == 0, r.stdout + r.stderr

    def test_spend_last_month_total_is_sum(self, tmp_path):
        # Own home with a cap of 2: this test can't cost more than $0.02.
        (tmp_path / "config.json").write_text(json.dumps({"max_ce_requests_per_day": 2}))
        env = {**os.environ, "CLI_ANYTHING_AWS_COST_HOME": str(tmp_path)}
        r = _run(["--json", "spend", "month", "--month", _last_month()], env=env)
        print(r.stdout)
        assert r.returncode == 0, r.stdout + r.stderr
        out = json.loads(r.stdout)
        again = json.loads(_run(["--json", "spend", "month", "--month", _last_month()], env=env).stdout)
        assert again["cache"]["hit"] is True and again["requests_sent"] == 0
        from decimal import Decimal
        assert sum(Decimal(x["amount"]) for x in out["lines"]) == Decimal(out["total"])
        assert len({(x["item"], x["project"]) for x in out["lines"]}) == len(out["lines"])
