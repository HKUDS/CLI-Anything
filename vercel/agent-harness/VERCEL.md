# Vercel harness: SOP

## What it wraps

Vercel billing charges, `GET https://api.vercel.com/v1/billing/charges?from=&to=[&teamId=]`. FOCUS v1.3 rows as JSONL. Plain `requests`, no SDK. Read-only.

Phase 3c of [HKUDS/CLI-Anything#791](https://github.com/HKUDS/CLI-Anything/issues/791). Feeds `cli-anything-devfinance`.

## Month window

Vercel charge days start at midnight America/Los_Angeles (08:00 UTC winter, 07:00 UTC summer). A month here = the LA calendar month, `from` inclusive, `to` exclusive, sent as UTC ISO. Output says `period_tz: "America/Los_Angeles"`. Default month = current LA month. The current UTC month asked for before its LA start (first 7-8 h): empty, `complete: false`, no request. devfinance goes by UTC and asks then.

## Output

`spend month` shape shared by every #791 spend harness (`core/spendmodel.py`), plus `period_tz`, `team`:

```json
{"month": "2026-11", "currency": "USD", "complete": true, "estimate": false, "total": "6.00",
 "period_tz": "America/Los_Angeles", "team": "team_abc",
 "lines": [{"item": "sku:fn_duration", "amount": "2.00", "project": "web"}]}
```

- Amount = `BilledCost` (what Vercel invoices, after commitment credits). Credits come negative and net out.
- `item` = `sku:<SkuId>`. `SkuId` is Vercel's stable id. `ServiceName` is a display name, so not used.
- `project` = `Tags.ProjectName` when `Tags` is an object. Any other type → null, never parsed from a string.
- Charge dated outside the LA month → error.
- `complete`: LA month ended 3+ days ago.

## Threat model

Protects one person or agent reading their own Vercel bill against a wrong total read as right, and a token leak.

- Wrong total. Bad JSONL line, charge without `BilledCost` / `SkuId` / `BillingCurrency` / `ChargePeriodStart`, non-number amount, other currency, HTTP error → error, no total.
- Token leak. From env only. Never on disk, never in output or errors.
- Query injection. `--team` / `VERCEL_TEAM_ID` must match `[A-Za-z0-9_-]{1,64}`.
- Read-only. No command writes to Vercel.

Out of scope: `orgId` (Enterprise org-wide) mode, usage quantities, invoices, spend management.

## Errors

`{"error", "type", "code", "retryable"}`, exit 1. `retryable: true` on network error, 429, 5xx. 503 `billing_data_unavailable` / `billing_data_rate_limited` names `Retry-After` when sent.

## Layout

```
vercel/agent-harness/
  VERCEL.md
  setup.py
  cli_anything/vercel/
    vercel_cli.py        commands, REPL
    core/client.py       HTTP, JSONL, LA month, rows
    core/spendmodel.py   shared spend output (same file in every spend harness)
    utils/repl_skin.py   unmodified plugin copy
    skills/SKILL.md
    tests/
```
