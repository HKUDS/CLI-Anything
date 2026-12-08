# Tests: cli-anything-aws-cost

## Part 1: plan

### Unit (`test_core.py`, `test_spendmodel.py`)

Fake boto3 clients. No AWS, no credentials, no charges.

- `core/spendmodel.py`: sum per (item, project), exact total, two currencies refused, empty month = 0, `dec` refuses None / bool / float / NaN / text, month parse, bounds, 3-day settle.
- `core/client.py`: request shape (UTC month, MONTHLY, NetUnblendedCost, SERVICE + TAG), `NextPageToken`, tag value and untagged → null, `Estimated` read, broken reply (no `ResultsByTime` / `Groups` / bool `Estimated` / metric / unit, wrong key count, other tag key) → error.
- Guard: log row on disk before each request, cache hit sends nothing, open month cached 6 h then refetched, closed but `Estimated` not final, `--refresh`, cap 0 refuses before any call and writes no log, cap hit mid-pagination → no total and no cache, cap counts today only, unreadable log fails closed, unwritable log sends nothing, dry run sends nothing and shows a cache hit, `RequestChangedException` / `InvalidNextTokenException` / throttling / network on page 2 → no total, no cache, both pages counted, no credentials → hint, tag key change → new cache key, other account → cache miss (and a file holding another account is a miss), bad STS account refused before any call, CE client has no automatic retries, pages after UTC midnight counted and stamped on the new day, bad config refused before any call.
- CLI: future month refused, status sends no Cost Explorer request, audit list.

Checked by breaking rules on purpose (cap check off, log after call, `Estimated` ignored, cache TTL off, bad log line skipped, tag key check off): each fails tests.

### E2E (`test_full_e2e.py`)

- Subprocess, no credentials (HOME, AWS config files, instance metadata all isolated): `--help`, missing credentials → `no_credentials` JSON error, bad month → JSON error, dry run without credentials → `no_credentials` and no log.
- Live (`CLI_ANYTHING_AWS_COST_LIVE=1` + AWS credentials): status, last month with its own home and a cap of 2 (max $0.02), total = sum, (item, project) unique, second run is a cache hit.

## Part 2: results

```
```
