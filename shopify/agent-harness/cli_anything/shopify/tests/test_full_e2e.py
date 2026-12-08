"""E2E tests for cli-anything-shopify.

TestCLISubprocess: installed command, no network. Guards fire before any call.
TestLive: real store, read-only. Skipped unless SHOPIFY_ACCESS_TOKEN is set. Uses SHOPIFY_STORE.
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


CLI_BASE = _resolve_cli("cli-anything-shopify", "cli_anything.shopify")


def _run(args, env=None):
    return subprocess.run(CLI_BASE + args, capture_output=True, text=True, env=env, timeout=120)


def _env(tmp_path, **extra):
    env = {k: v for k, v in os.environ.items() if k not in ['SHOPIFY_ACCESS_TOKEN']}
    env["CLI_ANYTHING_SHOPIFY_HOME"] = str(tmp_path)
    env["SHOPIFY_STORE"] = "dev-shop.myshopify.com"
    for t in ['SHOPIFY_ACCESS_TOKEN']:
        env[t] = "fake-not-used"
    env.update(extra)
    return env


class TestCLISubprocess:
    def test_help_lists_groups(self):
        r = _run(["--help"])
        assert r.returncode == 0 and "refund" in r.stdout and "order" in r.stdout

    def test_live_store_refused_before_network(self, tmp_path):
        r = _run(["--json", "order", "list"], env=_env(tmp_path))
        out = json.loads(r.stdout)
        assert r.returncode == 1 and "--live" in out["error"] and "Traceback" not in r.stderr

    def test_bad_amount_refused_before_network(self, tmp_path):
        (tmp_path / "config.json").write_text(json.dumps({"test_stores": []}))
        r = _run(["--json", "--live", "refund", "create", "1", "--amount", "0", "--yes"], env=_env(tmp_path))
        assert r.returncode == 1 and "--amount" in json.loads(r.stdout)["error"]

    def test_audit_list_empty(self, tmp_path):
        r = _run(["--json", "audit", "list"], env=_env(tmp_path))
        assert r.returncode == 0 and json.loads(r.stdout)["count"] == 0


@pytest.mark.skipif(not os.environ.get("SHOPIFY_ACCESS_TOKEN"), reason="SHOPIFY_ACCESS_TOKEN not set")
class TestLive:
    """Read-only against your store. Store must be in test_stores, or set CLI_ANYTHING_E2E_LIVE_FLAG=1."""

    def _args(self):
        return ["--json"] + (["--live"] if os.environ.get("CLI_ANYTHING_E2E_LIVE_FLAG") == "1" else [])

    def test_status(self):
        r = _run(self._args() + ["status"])
        print(r.stdout)
        assert r.returncode == 0, r.stdout + r.stderr

    def test_order_list(self):
        r = _run(self._args() + ["order", "list", "--limit", "3"])
        print(r.stdout)
        assert r.returncode == 0, r.stdout + r.stderr
