---
name: "cli-anything-vercel"
description: >-
  Vercel billing CLI for agents. Billed charges for a month per SKU and project, as decimal strings with a total. Read-only, token from env. Months follow Vercel's America/Los_Angeles charge days. Use when a task asks what Vercel cost, which project spent it, or feeds spend into devfinance.
---

# cli-anything-vercel

Vercel billing charges (FOCUS) as a CLI. Read-only. JSON with `--json`.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=vercel/agent-harness
export VERCEL_TOKEN=...
export VERCEL_TEAM_ID=team_...   # optional
```

## Rules for agents

- Put `--json` right after the command name.
- Months are LA months (`period_tz`). Say so when comparing with UTC-month vendors.
- `complete: false` → month open or just closed. Say the number may still grow.
- `retryable: true` (429, 503 billing data unavailable) → wait the `Retry-After` seconds in the error, retry once.
- 403 → token role can't read billing. Tell the user.
- Never print the token or ask for it in chat.

## Commands

```bash
cli-anything-vercel --json status [--team T]
cli-anything-vercel --json spend month [--month YYYY-MM] [--team T]
```

Output:

```json
{"month": "2026-11", "currency": "USD", "complete": true, "estimate": false, "total": "6.00",
 "period_tz": "America/Los_Angeles", "team": "team_abc",
 "lines": [{"item": "sku:fn_duration", "amount": "2.00", "project": "web"}]}
```
