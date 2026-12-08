# Tests: cli-anything-openai-billing

## Part 1: plan

### Unit (`test_core.py`, `test_spendmodel.py`)

Fake HTTP session. No key, no network.

- `core/spendmodel.py`: sum per (item, project), exact total = sum of lines, two currencies refused, empty month = 0, `dec` refuses None / bool / float / NaN / Infinity / text, month parse, month bounds, 3-day settle.
- `core/client.py`: pages follow `next_page` with the same params, `group_by` and `bucket_width` sent, broken page (no `has_more`, no cursor, no data, bucket without results) → error, JSON numbers parsed as Decimal (0.1 + 0.2 = 0.3), lower-case currency upper-cased, result without usable amount → error, null line item / project kept, 401 hint names Admin key, 429 and 5xx retryable, network error never shows the key.
- CLI: closed month (complete, lines merged, time window), open month estimate, future month refused before any call, two currencies refused, a 5xx on page 2 gives no total, missing key, status.

Checked by breaking rules on purpose (amount missing read as 0, `has_more` missing read as false, currency check off): each fails tests.

### E2E (`test_full_e2e.py`)

- Subprocess, no key: `--help`, missing key → JSON error, bad month → JSON error.
- Live (needs `OPENAI_ADMIN_KEY`): status, last month total = sum of lines, (item, project) unique.

## Part 2: results

```
```
