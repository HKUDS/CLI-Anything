# cli-anything-vercel

Vercel billed charges from the shell, per SKU and project. Read-only. JSON on every command.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=vercel/agent-harness
```

Python 3.10+. Deps: click, requests, prompt-toolkit, tzdata (time zone data for Windows).

## Setup

Token from https://vercel.com/account/tokens. Role on the team: Owner, Member, Developer, Security, Billing or Enterprise Viewer.

```bash
export VERCEL_TOKEN=...
export VERCEL_TEAM_ID=team_...      # optional, or --team
cli-anything-vercel --json status
```

Token read from env only. Never written to disk.

## Commands

```bash
cli-anything-vercel --json status [--team T]
cli-anything-vercel --json spend month [--month 2026-11] [--team T]
```

No args → REPL.

Months are America/Los_Angeles months, same as Vercel's charge days.

## Safety

- Any broken line or reply → error. No partial total.
- LA month closed < 3 days → `complete: false`.

## Tests

```bash
cd vercel/agent-harness
pip install -e ".[dev]"
python3 -m pytest cli_anything/vercel/tests/ -v
VERCEL_TOKEN=... VERCEL_TEAM_ID=team_... python3 -m pytest cli_anything/vercel/tests/test_full_e2e.py -v -s
```

Details: [VERCEL.md](../../VERCEL.md), [tests/TEST.md](tests/TEST.md).
