---
name: "cli-anything-openai-billing"
description: >-
  OpenAI org costs CLI for agents. Billed spend for a month per project and line item, as decimal strings with a total. Read-only, Admin key from env. Use when a task asks what OpenAI cost, which project spent it, or feeds spend into devfinance.
---

# cli-anything-openai-billing

OpenAI Costs API as a CLI. Read-only. JSON with `--json`.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=openai-billing/agent-harness
export OPENAI_ADMIN_KEY=sk-admin-...
```

## Rules for agents

- Put `--json` right after the command name.
- `complete: false` → month open or just closed. Say the number may still grow.
- `project` is an OpenAI project id (`proj_...`), not a name. Don't guess names.
- Errors: exit 1 + `{"error", "type", "code", "retryable"}`. `retryable: true` → wait, retry once. Else read the message. 401/403 → needs an Admin key, ask the user.
- Never print or ask the user to paste the key into chat.

## Commands

```bash
cli-anything-openai-billing --json status
cli-anything-openai-billing --json spend month [--month YYYY-MM]
```

Output:

```json
{"month": "2026-11", "currency": "USD", "complete": true, "estimate": false, "total": "12.40",
 "lines": [{"item": "line_item:gpt-6, input", "amount": "10.10", "project": "proj_abc"}]}
```
