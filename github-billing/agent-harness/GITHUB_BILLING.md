# GitHub billing harness: SOP

## What it wraps

GitHub enhanced billing usage API. Plain `requests`, no SDK. Read-only.

- Org: `GET /organizations/{org}/settings/billing/usage?year=&month=`. Token of an org admin.
- User: `GET /users/{username}/settings/billing/usage?year=&month=`. Token of that user.
- Headers: `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2026-03-10`.
- No pagination. One reply = whole month.

Phase 3c of [HKUDS/CLI-Anything#791](https://github.com/HKUDS/CLI-Anything/issues/791). Feeds `cli-anything-devfinance`.

Only on the enhanced billing platform. Older billing → 403/404 → error says so.

GitHub throttles with 403 or 429. `x-ratelimit-remaining: 0`, a `retry-after` header or a "rate limit" message → `code: rate_limited`, `retryable: true`, no billing hint.

## Output

`spend month` shape shared by every #791 spend harness (`core/spendmodel.py`), plus `account`:

```json
{"month": "2026-11", "currency": "USD", "complete": true, "estimate": false, "total": "6.00",
 "account": "acme",
 "lines": [{"item": "sku:actions/actions_linux", "amount": "2.00", "project": "acme/app"}]}
```

- Amount = `netAmount` (after discounts, what GitHub bills). Not `grossAmount`.
- `item` = `sku:<product>/<sku>`. `project` = `repositoryName` (`owner/repo`), or null (Copilot seats, storage without repo).
- Currency: reply has no currency field. GitHub bills in USD.
- Item dated outside the month asked → error.
- `complete`: month ended 3+ days ago. GitHub has no "final" flag.

## Threat model

Protects one person or agent reading their own GitHub bill against a wrong total read as right, and a token leak.

- Wrong total. Missing `usageItems`, item without `netAmount` / `product` / `sku` / `date`, non-number amount, HTTP error → error, no total.
- Token leak. From env only. Never on disk, never in output or errors.
- Path injection. `--org` / `--user` must match a GitHub login pattern before it goes in the URL.
- Read-only. No command writes to GitHub.

Out of scope: budgets, the preview `usage/summary` and premium-request endpoints, enterprise accounts, fine-grained token scoping.

## Errors

`{"error", "type", "code", "retryable"}`, exit 1. `retryable: true` on network error, 429, 5xx.

## Layout

```
github-billing/agent-harness/
  GITHUB_BILLING.md
  setup.py
  cli_anything/github_billing/
    github_billing_cli.py   commands, REPL
    core/client.py          HTTP, path, rows
    core/spendmodel.py      shared spend output (same file in every spend harness)
    utils/repl_skin.py      unmodified plugin copy
    skills/SKILL.md
    tests/
```
