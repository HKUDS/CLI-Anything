"""E2E tests for cli-anything-porkbun.

TestCLISubprocess: installed command, no keys, no network.
TestPublicPricing: real Porkbun API, public pricing endpoint, no keys.
TestSandbox: real Porkbun sandbox. Needs PORKBUN_API_KEY=pk1_sb_... and
PORKBUN_SECRET_API_KEY=sk1_sb_... Sandbox = fake credit, no real registry,
no charges. Live keys are never used here.
"""

import json
import os
import subprocess
import sys
import uuid

import pytest

from cli_anything.porkbun.core.money import to_cents


def _resolve_cli(name):
    """Resolve installed CLI command; falls back to python -m for dev.

    Set env CLI_ANYTHING_FORCE_INSTALLED=1 to require the installed command.
    """
    import shutil

    force = os.environ.get("CLI_ANYTHING_FORCE_INSTALLED", "").strip() == "1"
    path = shutil.which(name)
    if path:
        print(f"[_resolve_cli] Using installed command: {path}")
        return [path]
    if force:
        raise RuntimeError(f"{name} not found in PATH. Install with: pip install -e .")
    module = name.replace("cli-anything-", "cli_anything.") + "." + name.split("-")[-1] + "_cli"
    print(f"[_resolve_cli] Falling back to: {sys.executable} -m {module}")
    return [sys.executable, "-m", module]


CLI_BASE = _resolve_cli("cli-anything-porkbun")


def _run(args, env=None):
    full = dict(os.environ)
    full.update(env or {})
    return subprocess.run(CLI_BASE + args, capture_output=True, text=True, env=full)


NO_KEYS = {"PORKBUN_API_KEY": "", "PORKBUN_SECRET_API_KEY": ""}


class TestCLISubprocess:
    def test_help(self):
        r = _run(["--help"])
        assert r.returncode == 0
        for group in ("price", "domain", "report", "audit"):
            assert group in r.stdout

    def test_missing_keys(self, tmp_path):
        r = _run(["--json", "status"], {**NO_KEYS, "CLI_ANYTHING_PORKBUN_HOME": str(tmp_path)})
        assert r.returncode == 1
        assert "PORKBUN_API_KEY" in json.loads(r.stdout)["error"]

    def test_live_key_refused_before_network(self, tmp_path):
        r = _run(["--json", "domain", "register", "example.com", "--yes"],
                 {"PORKBUN_API_KEY": "pk1_not_real", "PORKBUN_SECRET_API_KEY": "sk1_not_real",
                  "CLI_ANYTHING_PORKBUN_HOME": str(tmp_path)})
        assert r.returncode == 1
        assert "--live" in json.loads(r.stdout)["error"]

    def test_auto_renew_dry_run_offline(self, tmp_path):
        r = _run(["--json", "domain", "auto-renew", "example.com", "off", "--dry-run"],
                 {**NO_KEYS, "CLI_ANYTHING_PORKBUN_HOME": str(tmp_path)})
        assert r.returncode == 0
        assert json.loads(r.stdout)["body"] == {"status": "off"}


class TestPublicPricing:
    """Hits the real public pricing endpoint. Needs network, no keys."""

    def test_price_list_com(self, tmp_path):
        r = _run(["--json", "price", "list", "--tld", "com,dev"],
                 {**NO_KEYS, "CLI_ANYTHING_PORKBUN_HOME": str(tmp_path)})
        assert r.returncode == 0, r.stdout + r.stderr
        pricing = json.loads(r.stdout)["pricing"]
        assert set(pricing) == {"com", "dev"}
        for tld, p in pricing.items():
            for field in ("registration", "renewal"):
                cents = to_cents(p[field])
                assert 100 <= cents <= 20000, (tld, field, p[field])
            print(f"\n  .{tld}: register {p['registration']} / renew {p['renewal']} USD")


_SANDBOX = os.environ.get("PORKBUN_API_KEY", "").startswith("pk1_sb_")


@pytest.mark.skipif(not _SANDBOX, reason="needs PORKBUN_API_KEY=pk1_sb_... sandbox key")
class TestSandbox:
    def _json(self, args, home):
        r = _run(["--json", *args], {"CLI_ANYTHING_PORKBUN_HOME": str(home)})
        assert r.returncode == 0, f"{args}: {r.stdout} {r.stderr}"
        return json.loads(r.stdout)

    def test_buy_flow(self, tmp_path):
        assert self._json(["status"], tmp_path)["credentials_valid"] is True

        name = f"cli-anything-e2e-{uuid.uuid4().hex[:10]}.com"
        chk = self._json(["domain", "check", name], tmp_path)
        assert chk["available"] is True and chk["price_cents"] > 0

        quote = self._json(["domain", "register", name, "--dry-run"], tmp_path)
        assert quote["dry_run"] is True and quote["would_succeed"] is True
        assert quote["cost"] >= chk["price_cents"]

        no_yes = _run(["--json", "domain", "register", name], {"CLI_ANYTHING_PORKBUN_HOME": str(tmp_path)})
        assert no_yes.returncode == 1 and "--yes" in json.loads(no_yes.stdout)["error"]

        order = self._json(["domain", "register", name, "--yes"], tmp_path)
        assert order["orderId"] and order["cost"] == quote["cost"]
        print(f"\n  Sandbox registered {name} for {quote['cost_display']} (order {order['orderId']})")

        listed = self._json(["domain", "list"], tmp_path)
        assert name in [d["domain"] for d in listed["data"]]

        self._json(["domain", "auto-renew", name, "off"], tmp_path)

        forecast = self._json(["report", "renewals", "--days", "400"], tmp_path)
        assert name in [d["domain"] for d in forecast["domains"]]

        rows = self._json(["audit", "list"], tmp_path)["data"]
        # Each write: a pending row before the call, then its outcome row.
        assert [(e["action"], e.get("outcome"), e["ok"]) for e in rows] == [
            ("domain.register", "pending", False), ("domain.register", None, True),
            ("domain.auto_renew", "pending", False), ("domain.auto_renew", None, True)]
