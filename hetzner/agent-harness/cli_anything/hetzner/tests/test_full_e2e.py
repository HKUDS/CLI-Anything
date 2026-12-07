"""E2E tests for cli-anything-hetzner.

TestCLISubprocess: installed command, no token, no network.
TestReadOnly: real Hetzner API, read-only. Needs HCLOUD_TOKEN.
TestSpend: creates and deletes one real server. Needs HCLOUD_TOKEN and
CLI_ANYTHING_HETZNER_E2E_SPEND=1. Hetzner has no sandbox, so this costs
one billed hour of the cheapest x86 type (about 0.01 EUR).
"""

import json
import os
import subprocess
import sys
import uuid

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


CLI_BASE = _resolve_cli("cli-anything-hetzner")


def _run(args, env=None):
    full = dict(os.environ)
    full.update(env or {})
    return subprocess.run(CLI_BASE + args, capture_output=True, text=True, env=full)


def _json(args, home, env=None):
    r = _run(["--json", *args], {"CLI_ANYTHING_HETZNER_HOME": str(home), **(env or {})})
    assert r.returncode == 0, f"{args}: {r.stdout} {r.stderr}"
    return json.loads(r.stdout)


class TestCLISubprocess:
    def test_help(self):
        r = _run(["--help"])
        assert r.returncode == 0
        for group in ("server", "server-type", "report", "audit"):
            assert group in r.stdout

    def test_missing_token(self, tmp_path):
        r = _run(["--json", "server", "list"],
                 {"HCLOUD_TOKEN": "", "CLI_ANYTHING_HETZNER_HOME": str(tmp_path)})
        assert r.returncode == 1 and "HCLOUD_TOKEN" in json.loads(r.stdout)["error"]

    def test_bad_label_before_network(self, tmp_path):
        r = _run(["--json", "server", "create", "x", "--type", "cx22", "--image", "u",
                  "--location", "nbg1", "--label", "bad"],
                 {"HCLOUD_TOKEN": "not-used", "CLI_ANYTHING_HETZNER_HOME": str(tmp_path)})
        assert r.returncode == 1 and "k=v" in json.loads(r.stdout)["error"]


_TOKEN = bool(os.environ.get("HCLOUD_TOKEN", "").strip())


@pytest.mark.skipif(not _TOKEN, reason="needs HCLOUD_TOKEN")
class TestReadOnly:
    def test_status(self, tmp_path):
        out = _json(["status"], tmp_path)
        assert out["currency"] and out["servers"] >= 0

    def test_server_types_sorted(self, tmp_path):
        out = _json(["server-type", "list", "--arch", "x86"], tmp_path)
        prices = [float(r["monthly_gross"]) for r in out["data"]]
        assert prices and prices == sorted(prices)
        print(f"\n  Cheapest x86: {out['data'][0]['name']} in {out['data'][0]['location']} "
              f"{out['data'][0]['monthly_gross']} {out['currency']}/month")

    def test_catalog(self, tmp_path):
        assert _json(["location", "list"], tmp_path)["count"] > 0
        assert any(i["name"].startswith("ubuntu") for i in _json(["image", "list", "--arch", "x86"], tmp_path)["data"])

    def test_report_cost(self, tmp_path):
        out = _json(["report", "cost"], tmp_path)
        assert float(out["total_monthly_gross"]) >= 0


_SPEND = _TOKEN and os.environ.get("CLI_ANYTHING_HETZNER_E2E_SPEND") == "1"


@pytest.mark.skipif(not _SPEND, reason="needs HCLOUD_TOKEN and CLI_ANYTHING_HETZNER_E2E_SPEND=1 (real money)")
@pytest.mark.skipif(os.name == "nt", reason="creates without --ssh-key: password creates are refused on Windows")
class TestSpend:
    def test_create_list_delete(self, tmp_path):
        cheapest = _json(["server-type", "list", "--arch", "x86"], tmp_path)["data"][0]
        ubuntu = sorted(i["name"] for i in _json(["image", "list", "--arch", "x86"], tmp_path)["data"]
                        if i["name"].startswith("ubuntu"))[-1]
        cap = str(float(cheapest["monthly_gross"]) + 5)  # type price + primary IPv4 headroom
        fleet = float(_json(["report", "cost"], tmp_path)["total_monthly_gross"])
        (tmp_path / "config.json").write_text(json.dumps(
            {"max_server_monthly": cap, "monthly_budget": str(fleet + float(cap))}))

        name = f"cli-anything-e2e-{uuid.uuid4().hex[:8]}"
        args = ["server", "create", name, "--type", cheapest["name"], "--image", ubuntu,
                "--location", cheapest["location"], "--label", "cli-anything-e2e=1"]
        quote = _json([*args, "--dry-run"], tmp_path)
        assert quote["allowed"] is True

        created = None
        try:
            # Inside the try: if the create fails after Hetzner accepted it,
            # cleanup still finds the server by its unique name.
            created = _json([*args, "--yes"], tmp_path)
            assert created["id"] and created["monthly_gross"] == quote["monthly_gross"]
            pw = created["root_password_file"]
            assert pw and oct(os.stat(pw).st_mode & 0o777) == "0o600"
            print(f"\n  Created {name} ({cheapest['name']}, {cheapest['location']}) id {created['id']}")
            listed = _json(["server", "list", "--label-selector", "cli-anything-e2e=1"], tmp_path)
            assert created["id"] in [s["id"] for s in listed["data"]]
        finally:
            ids = [created["id"]] if created else [
                s["id"] for s in _json(["server", "list", "--label-selector", "cli-anything-e2e=1"],
                                       tmp_path)["data"] if s["name"] == name]
            for sid in ids:
                gone = _json(["server", "delete", "--id", str(sid), "--yes"], tmp_path)
                assert gone["id"] == sid
        rows = _json(["audit", "list"], tmp_path)["data"]
        # Each write: a pending row before the call, then its outcome row.
        assert [(e["action"], e.get("outcome"), e["ok"]) for e in rows] == [
            ("server.create", "pending", False), ("server.create", None, True),
            ("server.delete", "pending", False), ("server.delete", None, True)]
