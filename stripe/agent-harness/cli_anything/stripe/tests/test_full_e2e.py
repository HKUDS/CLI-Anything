"""E2E tests for cli-anything-stripe.

TestCLISubprocess runs the installed command with no Stripe key.
TestStripeTestMode hits the real Stripe API in test mode and needs
STRIPE_API_KEY=sk_test_... (or rk_test_...). Live keys are refused.
"""

import json
import os
import subprocess
import sys
import time

import pytest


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


CLI_BASE = _resolve_cli("cli-anything-stripe")


def _run(args, env_overrides=None, check=False):
    env = dict(os.environ)
    env.update(env_overrides or {})
    return subprocess.run(CLI_BASE + args, capture_output=True, text=True, env=env, check=check)


class TestCLISubprocess:
    def test_help(self):
        r = _run(["--help"])
        assert r.returncode == 0
        for group in ("product", "price", "payment-link", "refund", "report"):
            assert group in r.stdout

    def test_dry_run_without_key(self, tmp_path):
        r = _run(["--json", "product", "create", "--name", "Pro", "--dry-run"],
                 {"STRIPE_API_KEY": "", "CLI_ANYTHING_STRIPE_HOME": str(tmp_path)})
        assert r.returncode == 0, r.stderr
        out = json.loads(r.stdout)
        assert out["dry_run"] is True and out["params"] == {"name": "Pro"}

    def test_missing_key_error_is_json(self, tmp_path):
        r = _run(["--json", "product", "list"],
                 {"STRIPE_API_KEY": "", "CLI_ANYTHING_STRIPE_HOME": str(tmp_path)})
        assert r.returncode == 1
        assert "STRIPE_API_KEY" in json.loads(r.stdout)["error"]

    def test_live_key_refused_before_network(self, tmp_path):
        r = _run(["--json", "status"],
                 {"STRIPE_API_KEY": "sk_live_not_a_real_key", "CLI_ANYTHING_STRIPE_HOME": str(tmp_path)})
        assert r.returncode == 1
        assert "--live" in json.loads(r.stdout)["error"]

    def test_publishable_key_refused(self, tmp_path):
        r = _run(["--json", "status"],
                 {"STRIPE_API_KEY": "pk_test_x", "CLI_ANYTHING_STRIPE_HOME": str(tmp_path)})
        assert r.returncode == 1
        assert "pk_" in json.loads(r.stdout)["error"]


_KEY = os.environ.get("STRIPE_API_KEY", "")
_HAS_TEST_KEY = _KEY.startswith(("sk_test_", "rk_test_"))


@pytest.mark.skipif(not _HAS_TEST_KEY, reason="needs STRIPE_API_KEY=sk_test_... (Stripe test mode)")
class TestStripeTestMode:
    """Seller flow against real Stripe test mode. Creates objects, then archives them."""

    def _json(self, args, home):
        r = _run(["--json", *args], {"CLI_ANYTHING_STRIPE_HOME": str(home)})
        assert r.returncode == 0, f"{args} failed: {r.stdout} {r.stderr}"
        return json.loads(r.stdout)

    def test_status(self, tmp_path):
        out = self._json(["status"], tmp_path)
        assert out["mode"] == "test"
        assert isinstance(out["available"], dict)

    def test_sell_flow(self, tmp_path):
        name = f"cli-anything e2e {int(time.time())}"
        prod = self._json(["product", "create", "--name", name], tmp_path)
        assert prod["id"].startswith("prod_") and prod["name"] == name

        price = self._json(["price", "create", "--product", prod["id"], "--amount", "9.99",
                            "--currency", "usd", "--interval", "month"], tmp_path)
        assert price["unit_amount"] == 999
        assert price["recurring"]["interval"] == "month"

        link = self._json(["payment-link", "create", "--price", price["id"]], tmp_path)
        assert link["url"].startswith("https://buy.stripe.com/")
        print(f"\n  Payment link: {link['url']}")

        listed = self._json(["price", "list", "--product", prod["id"]], tmp_path)
        assert price["id"] in [p["id"] for p in listed["data"]]

        off = self._json(["payment-link", "deactivate", link["id"]], tmp_path)
        assert off["active"] is False
        arch = self._json(["product", "archive", prod["id"]], tmp_path)
        assert arch["active"] is False

        actions = [e["action"] for e in self._json(["audit", "list"], tmp_path)["data"]]
        assert actions == ["product.create", "price.create", "payment_link.create",
                           "payment_link.deactivate", "product.archive"]

    def test_report_mrr(self, tmp_path):
        out = self._json(["report", "mrr"], tmp_path)
        assert isinstance(out["mrr"], dict)
        assert out["subscriptions_counted"] >= 0

    def test_refund_unknown_payment_intent_fails_cleanly(self, tmp_path):
        r = _run(["--json", "refund", "create", "--payment-intent", "pi_does_not_exist", "--dry-run"],
                 {"CLI_ANYTHING_STRIPE_HOME": str(tmp_path)})
        assert r.returncode == 1
        assert "pi_does_not_exist" in json.loads(r.stdout)["error"]
