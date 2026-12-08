---
name: "cli-anything-github-billing"
description: >-
  GitHub billing CLI for agents. Net billed usage for a month (Actions, Packages, Copilot, storage) per product, SKU and repo, as decimal strings with a total. Read-only, token from env, org or user account. Use when a task asks what GitHub cost, which repo spent it, or feeds spend into devfinance.
---

# cli-anything-github-billing

GitHub enhanced billing usage as a CLI. Read-only. JSON with `--json`.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=github-billing/agent-harness
export GITHUB_TOKEN=ghp_...
```

## Rules for agents

- Put `--json` right after the command name.
- Pass exactly one of `--org` or `--user`. Ask the user which account if unsure.
- `complete: false` → month open or just closed. Say the number may still grow.
- 403/404 error naming enhanced billing → account not on it, or token not an org admin. Tell the user, don't retry.
- `code: rate_limited` (403 or 429 from GitHub throttling) → wait the time in the message, retry once.
- `retryable: true` → wait, retry once.
- Never print the token or ask for it in chat.

## Commands

```bash
cli-anything-github-billing --json status --org my-org
cli-anything-github-billing --json spend month --org my-org [--month YYYY-MM]
cli-anything-github-billing --json spend month --user me
```

Output:

```json
{"month": "2026-11", "currency": "USD", "complete": true, "estimate": false, "total": "6.00",
 "account": "my-org",
 "lines": [{"item": "sku:actions/actions_linux", "amount": "2.00", "project": "my-org/app"}]}
```
