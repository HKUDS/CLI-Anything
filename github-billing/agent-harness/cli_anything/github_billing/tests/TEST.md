# Tests: cli-anything-github-billing

## Part 1: plan

### Unit (`test_core.py`, `test_spendmodel.py`)

Fake HTTP session. No token, no network.

- `core/spendmodel.py`: sum per (item, project), exact total, two currencies refused, empty month = 0, `dec` refuses None / bool / float / NaN / text, month parse, bounds, 3-day settle.
- `core/client.py`: org and user paths, login check (no `../`, `/`, spaces), exactly one account, request params and headers (API version, bearer), `netAmount` used not `grossAmount`, repo kept, item without `netAmount` / `sku` / in-month date → error, no `usageItems` → error, 403/404 hint names enhanced billing, 429 and 5xx retryable, throttled 403 / 429 (remaining 0, retry-after, rate limit message) → `rate_limited`, retryable, no billing hint, network error never shows the token.
- CLI: org month (complete, lines merged, account field), open month estimate, one account required before any call, future month refused, missing token, status.

Checked by breaking rules on purpose (missing `netAmount` read as 0, `grossAmount` summed, date check off, login check off): each fails tests.

### E2E (`test_full_e2e.py`)

- Subprocess, no token: `--help`, missing token → JSON error, bad month → JSON error, no account → JSON error.
- Live (needs `GITHUB_TOKEN`, `CLI_ANYTHING_GITHUB_BILLING_ACCOUNT=org:NAME|user:NAME`): status, last month total = sum of lines, (item, project) unique.

## Part 2: results

```
```
