---
name: "cli-anything-aws-cost"
description: >-
  AWS Cost Explorer CLI for agents. Spend for a month per service and project tag, as decimal strings with a total. Read-only. Each Cost Explorer request costs $0.01, so results are cached and requests capped per day. Use when a task asks what AWS cost, which project spent it, or feeds spend into devfinance.
---

# cli-anything-aws-cost

AWS Cost Explorer as a CLI. Read-only. JSON with `--json`.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=aws-cost/agent-harness
export AWS_PROFILE=...
```

## Rules for agents

- Put `--json` right after the command name.
- Every cache miss costs $0.01 per page. Don't loop. Don't pass `--refresh` unless the user asks for fresh numbers.
- Unsure if a call costs money → `--dry-run` first (cache hit or price, no Cost Explorer request).
- `GuardError` = daily cap reached or request log broken. Don't retry. Tell the user. Don't edit `config.json` yourself.
- `complete: false` → month open, just closed, or AWS still marks it `Estimated`.
- `project: null` = untagged spend. Tag key must be an activated cost allocation tag.
- `no_credentials` → ask the user to set up AWS credentials. Never ask for keys in chat.

## Commands

```bash
cli-anything-aws-cost --json status                                    # free
cli-anything-aws-cost --json spend month [--month YYYY-MM] [--dry-run] [--refresh]
cli-anything-aws-cost --json audit list
```

Output:

```json
{"month": "2026-11", "currency": "USD", "complete": true, "estimate": false, "total": "41.20",
 "requests_sent": 1, "cache": {"hit": false, "final": true},
 "lines": [{"item": "service:Amazon Simple Storage Service", "amount": "11.10", "project": null}]}
```
