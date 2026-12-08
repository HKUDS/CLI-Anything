# OpenAI billing harness: SOP

## What it wraps

OpenAI Costs API, `GET https://api.openai.com/v1/organization/costs`. Plain `requests`, no SDK. Read-only.

Phase 3c of [HKUDS/CLI-Anything#791](https://github.com/HKUDS/CLI-Anything/issues/791). Feeds `cli-anything-devfinance`.

## Call

- `start_time`, `end_time`: Unix seconds, UTC month `[start, end)`.
- `bucket_width=1d` (only value the API takes), `limit=31`.
- `group_by=project_id&group_by=line_item`.
- Pages: `has_more` + `next_page` cursor, same params each page. Max 100 pages, then error.
- Auth: `Authorization: Bearer $OPENAI_ADMIN_KEY`. Admin key only. Project keys get 401/403.

## Output

`spend month` shape shared by every #791 spend harness (`core/spendmodel.py`):

```json
{"month": "2026-11", "currency": "USD", "complete": true, "estimate": false,
 "total": "12.40",
 "lines": [{"item": "line_item:gpt-6, input", "amount": "10.10", "project": "proj_abc"}]}
```

- `item` = `line_item:<line_item>`. Null line item → `line_item:none`.
- `project` = OpenAI `project_id`, or null. Mapping to your own project names: devfinance config.
- Amount JSON numbers parsed to `Decimal` (`parse_float`), never float.
- Currency comes lower case, output upper case. Two currencies in one reply → error.
- `complete`: month ended 3+ days ago. OpenAI has no "final" flag, so late usage in the first days after month end is possible. `estimate = not complete`.

## Threat model

Protects one person or agent reading their own org's spend against two mistakes: a wrong total read as right, and the key leaking.

- Wrong total. Missing `amount`, non-number value, broken page (`has_more` not bool, no cursor), HTTP error mid-pagination → error, no total. Never a partial sum, never $0.
- Key leak. Key read from env only. Never written to disk, never in output or errors. Network errors print only the exception type.
- Read-only. No command writes to OpenAI.

Out of scope: Admin key scoping (OpenAI side), cost by user or API key, usage (tokens) endpoints, invoices and credits.

## Errors

`{"error", "type", "code", "retryable"}`, exit 1. `retryable: true` on network error, 429, 5xx.

## Layout

```
openai-billing/agent-harness/
  OPENAI_BILLING.md
  setup.py
  cli_anything/openai_billing/
    openai_billing_cli.py   commands, REPL
    core/client.py          HTTP, pagination, rows
    core/spendmodel.py      shared spend output (same file in every spend harness)
    utils/repl_skin.py      unmodified plugin copy
    skills/SKILL.md
    tests/
```
