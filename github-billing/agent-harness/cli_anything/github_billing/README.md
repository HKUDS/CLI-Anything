# cli-anything-github-billing

GitHub billed usage from the shell: Actions, Packages, Copilot, storage. Per repo, net of discounts. Read-only. JSON on every command.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=github-billing/agent-harness
```

Python 3.10+. Deps: click, requests, prompt-toolkit.

## Setup

Needs the enhanced billing platform. Org usage: token of an org admin. User usage: token of that user.

```bash
export GITHUB_TOKEN=ghp_...
cli-anything-github-billing --json status --org my-org
```

Token read from env only. Never written to disk.

## Commands

```bash
cli-anything-github-billing --json status --org O | --user U
cli-anything-github-billing --json spend month --org O | --user U [--month 2026-11]
```

No args → REPL.

`spend month` → `{"month", "currency", "complete", "estimate", "total", "account", "lines": [{"item", "amount", "project"}]}`. `project` = `owner/repo` or null.

## Safety

- Any broken reply → error. No partial total.
- Month closed < 3 days → `complete: false`.

## Tests

```bash
cd github-billing/agent-harness
pip install -e ".[dev]"
python3 -m pytest cli_anything/github_billing/tests/ -v
GITHUB_TOKEN=... CLI_ANYTHING_GITHUB_BILLING_ACCOUNT=org:my-org python3 -m pytest cli_anything/github_billing/tests/test_full_e2e.py -v -s
```

Details: [GITHUB_BILLING.md](../../GITHUB_BILLING.md), [tests/TEST.md](tests/TEST.md).
