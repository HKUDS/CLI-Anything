# Tests: cli-anything-vercel

## Part 1: plan

### Unit (`test_core.py`, `test_spendmodel.py`)

Fake HTTP session. No token, no network.

- `core/spendmodel.py`: sum per (item, project), exact total, two currencies refused, empty month = 0, `dec` refuses None / bool / float / NaN / text, month parse, bounds, 3-day settle.
- `core/client.py`: LA month bounds across DST (07:00 / 08:00 UTC), request params and bearer, JSONL parsed as Decimal (0.1 + 0.2 = 0.3), blank lines skipped, bad line or non-object → error, project only from a `Tags` object (string `"[object Object]"` → null, empty name → null), charge without `BilledCost` / `SkuId` / valid date or outside the LA month → error, 503 `billing_data_unavailable` retryable with `Retry-After`, 429 and 5xx retryable, 403 not, network error never shows the token, team id check, `setup.py` declares `tzdata` (no system time zone database on Windows).
- CLI: month (lines merged, credit nets out, `period_tz`), default month = LA month (Dec 1 05:00 UTC → November), other currency refused, bad / future month refused before any call, missing token, status window.

Checked by breaking rules on purpose (date window off, project parsed from a string, retryable off, UTC month instead of LA, bad JSONL line skipped): each fails tests.

### E2E (`test_full_e2e.py`)

- Subprocess, no token: `--help`, missing token → JSON error, bad month → JSON error.
- Live (needs `VERCEL_TOKEN`, optional `VERCEL_TEAM_ID`): status, last month total = sum of lines, (item, project) unique.

## Part 2: results

```
```
