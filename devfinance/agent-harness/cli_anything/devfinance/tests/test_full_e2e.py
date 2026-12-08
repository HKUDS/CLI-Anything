"""E2E tests for cli-anything-devfinance.

TestCLISubprocess: installed command, no sibling CLIs on PATH.
TestFakeSiblings: real subprocess path. The test writes small executables named
  cli-anything-stripe / -hetzner / -porkbun / -firefly-iii that print the same
  JSON shapes the real harnesses print (#792, #793, #794, firefly-iii), puts them
  first on PATH, and runs the full flow.
TestLive: real sibling CLIs with real keys. Opt-in: CLI_ANYTHING_DEVFINANCE_LIVE=1.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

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


CLI_BASE = _resolve_cli("cli-anything-devfinance")


def _run(args, env):
    return subprocess.run(CLI_BASE + args, capture_output=True, text=True, env=env)


def _env(home, path_dirs=()):
    env = dict(os.environ)
    env["CLI_ANYTHING_DEVFINANCE_HOME"] = str(home)
    # CLI_BASE and fake scripts use absolute paths. Keep the venv bin off PATH so
    # sibling harnesses installed in the same venv don't leak into offline tests.
    env["PATH"] = os.pathsep.join([*map(str, path_dirs), "/usr/bin", "/bin"])
    return env


FAKES = {
    "cli-anything-stripe": {("report", "mrr", "--by", "product"): {"mrr": {"usd": 50000}, "by_product": [
        {"product": "prod_a", "name": "Pro", "project": None, "currency": "usd", "mrr": 50000}]}},
    "cli-anything-hetzner": {("report", "cost"): {
        "currency": "EUR",
        "servers": [{"id": 1, "name": "web", "status": "running", "monthly_gross": "4.51"},
                    {"id": 2, "name": "old", "status": "off", "monthly_gross": "4.51"}],
        "off_but_billed": [{"id": 2, "name": "old", "monthly_gross": "4.51"}]}},
    "cli-anything-porkbun": {("report", "renewals", "--days", "3660"): {"domains": [
        {"domain": "mine.dev", "expireDate": "2099-01-01", "auto_renew": True, "renewal_cents": 1200}],
        "unknown_tld": []}},
}

FAKE_SCRIPT = '''#!{python}
import json, sys
args = sys.argv[1:]
assert args[0] == "--json", args
table = {table}
key = repr(tuple(args[1:]))
if key not in table:
    print(json.dumps({{"error": "unexpected args " + key}})); sys.exit(1)
print(json.dumps(table[key]))
'''

FIREFLY_SCRIPT = '''#!{python}
# Fake Firefly: transactions kept in a JSON file. Writes also go to the log.
import json, os, sys
log = {log!r}
store = log + ".store"
args = sys.argv[1:]
opt = dict(zip(args[3::2], args[4::2]))
groups = json.load(open(store)) if os.path.exists(store) else []
if args[1:3] == ["accounts", "get"]:
    print(json.dumps({{"data": {{"id": opt["--id"], "attributes": {{"currency_code": "EUR"}}}}}})); sys.exit(0)
if args[1:3] == ["transactions", "list"]:
    rows = [g for g in groups if g["source_id"] == opt["--source-account"]]
    print(json.dumps({{"data": [{{"id": g["id"], "attributes": {{"transactions": [
        {{"description": g["description"], "amount": g["amount"], "source_id": g["source_id"],
          "type": "withdrawal", "tags": g["tags"]}}]}}}} for g in rows],
        "meta": {{"pagination": {{"total_pages": 1}}}}}})); sys.exit(0)
open(log, "a").write(json.dumps(args) + "\\n")
if args[1:3] == ["transactions", "create"]:
    groups.append({{"id": str(len(groups) + 1), "description": opt["--description"],
                    "amount": opt["--amount"], "source_id": opt["--source-account"],
                    "tags": opt["--tags"].split(",")}})
elif args[1:3] == ["transactions", "update"]:
    next(g for g in groups if g["id"] == opt["--id"])["amount"] = opt["--amount"]
json.dump(groups, open(store, "w"))
print(json.dumps({{"data": {{"id": groups[-1]["id"]}}}}))
'''


def _make_fakes(bin_dir: Path, firefly_log: Path):
    bin_dir.mkdir()
    for exe, table in FAKES.items():
        p = bin_dir / exe
        p.write_text(FAKE_SCRIPT.format(python=sys.executable,
                                        table=repr({repr(k): v for k, v in table.items()})))
        p.chmod(0o755)
    p = bin_dir / "cli-anything-firefly-iii"
    p.write_text(FIREFLY_SCRIPT.format(python=sys.executable, log=str(firefly_log)))
    p.chmod(0o755)


class TestCLISubprocess:
    def test_help(self, tmp_path):
        r = _run(["--help"], _env(tmp_path))
        assert r.returncode == 0
        for word in ("pull", "report", "find", "ledger"):
            assert word in r.stdout

    def test_sources_none_installed(self, tmp_path):
        r = _run(["--json", "sources"], _env(tmp_path))
        rows = json.loads(r.stdout)["data"]
        assert {x["name"] for x in rows} == {"stripe", "hetzner", "porkbun", "aws", "openai", "github", "vercel"}
        assert {x["name"] for x in rows if x["enabled"]} == {"stripe", "hetzner", "porkbun"}
        assert not any(x["installed"] for x in rows)

    def test_report_without_snapshot(self, tmp_path):
        r = _run(["--json", "report", "month"], _env(tmp_path))
        assert r.returncode == 1 and "pull" in json.loads(r.stdout)["error"]

    def test_pull_with_no_siblings(self, tmp_path):
        r = _run(["--json", "pull"], _env(tmp_path))
        assert r.returncode == 1
        assert "not installed" in json.loads(r.stdout)["error"]


class TestFakeSiblings:
    def test_full_flow(self, tmp_path):
        home, bin_dir, ff_log = tmp_path / "home", tmp_path / "bin", tmp_path / "firefly.log"
        home.mkdir()
        (home / "config.json").write_text(json.dumps(
            {"base_currency": "USD", "fx": {"EUR": "1.10"}, "cash": {"amount": "1000", "currency": "USD"}}))
        _make_fakes(bin_dir, ff_log)
        env = _env(home, [bin_dir])

        def ok(args):
            r = _run(["--json", *args], env)
            assert r.returncode == 0, f"{args}: {r.stdout} {r.stderr}"
            return json.loads(r.stdout)

        assert all(x["installed"] for x in ok(["sources"])["data"] if x["enabled"])

        pulled = ok(["pull"])
        assert pulled["by_source"] == {"stripe": 1, "hetzner": 2, "porkbun": 1} and pulled["errors"] == {}
        assert Path(pulled["snapshot"]).is_file()

        month = ok(["report", "month"])
        # revenue 500.00; spend 9.02 EUR * 1.10 = 9.922 + 1.00 USD = 10.922 -> net 489.078
        assert month["revenue"] == {"USD": "500.00"} and month["net_base"] == "489.08"

        assert ok(["report", "burn"])["avg_net_base"] == "489.08"
        assert ok(["report", "runway"])["status"] == "profitable"

        unused = ok(["find", "unused"])
        assert [x["item"] for x in unused["data"]] == ["server:2"]

        plan = ok(["ledger", "sync", "--firefly-account", "7", "--currency", "EUR", "--dry-run"])
        assert len(plan["create"]) == 2 and plan["currency_ok"] is True and plan["complete"] is True
        r = _run(["--json", "ledger", "sync", "--firefly-account", "7", "--yes"], env)  # USD lines, EUR account
        assert r.returncode == 1 and "in EUR, lines are USD" in json.loads(r.stdout)["error"]
        assert not ff_log.exists()

        first = ok(["ledger", "sync", "--firefly-account", "7", "--currency", "EUR", "--yes"])
        assert first["created"] == 2 and first["updated"] == 0
        sent = [json.loads(x) for x in ff_log.read_text().splitlines()]
        assert sent[0][:3] == ["--json", "transactions", "create"]
        assert "hetzner server:1 " + month["month"] in sent[0]

        # Re-run reads Firefly first: nothing new to write.
        again = ok(["ledger", "sync", "--firefly-account", "7", "--currency", "EUR", "--yes"])
        assert again["created"] == 0 and again["updated"] == 0 and again["unchanged"] == 2
        assert len(ff_log.read_text().splitlines()) == 2

        results = [(x["action"], x["result"]) for x in ok(["audit", "list"])["data"]]
        assert results == [("ledger.create", "ok"), ("ledger.create", "ok")]
        print(f"\n  Snapshot: {pulled['snapshot']}\n  Net {month['net_base']} USD/month (estimate)")


@pytest.mark.skipif(os.environ.get("CLI_ANYTHING_DEVFINANCE_LIVE") != "1",
                    reason="opt-in: CLI_ANYTHING_DEVFINANCE_LIVE=1 with real sibling CLIs + keys")
class TestLive:
    def test_pull_and_month(self, tmp_path):
        env = dict(os.environ, CLI_ANYTHING_DEVFINANCE_HOME=str(tmp_path))
        r = _run(["--json", "pull"], env)
        assert r.returncode == 0, r.stdout + r.stderr
        print("\n  " + r.stdout)
        r = _run(["--json", "report", "month"], env)
        assert r.returncode == 0, r.stdout + r.stderr
        print("\n  " + r.stdout)
