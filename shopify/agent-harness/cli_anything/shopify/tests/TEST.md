# Tests: cli-anything-shopify

## Part 1: plan

### Unit (`test_core.py`)

Fake GraphQL session. No network, no token, no store.

- `core/refunds.py`: picks the first payment with enough left, failed refunds ignored, CAPTURE counts, more than any one payment → refused naming the max and order total, refund without parent / missing amount / second currency / no transactions → refused.
- `core/client.py`: URL with pinned version, token header, THROTTLED read retryable, network error never shows the token, write outcomes (userErrors, THROTTLED, 4xx → failed; GraphQL error during execution, 5xx, no payload, network → unknown), id parsing (number or gid, wrong kind refused).
- `core/storeguard.py` through the CLI: live store needs `--live` even to read, `--live` on a test store refused, refund dry run sends nothing and shows `blocked_by`, refund needs `--yes`, refund sends `@idempotent(key:)` = audit key with exact transaction input, `pending` + `ok` rows, timeout → every write (fulfill too) refused naming the key until `audit resolve`, userErrors → failed and not blocking, daily cap counts ok + open not failed, live refund without caps refused, bad amounts refused before any call, unreadable audit → no write, resolve unknown key, missing env, store name check, bad config.
- Commands: status, order list paging, fulfill only OPEN / IN_PROGRESS fulfillment orders with tracking, nothing open → refused, checkout link input + invoice URL, live checkout link needs `--yes`, cut lists: `order get` names truncated line items, refund refused when transactions fill the read (planner check, dry run too), fulfill refused when fulfillment orders have more pages, product list flags truncated variants with the real count.

Checked by breaking rules on purpose (open-attempt rule off, failed counted in daily cap, live caps not required, no `pending` row, every GraphQL error read as failed, planner ignores what is left, live write without `--yes`, live store without `--live`): each fails tests.

### E2E (`test_full_e2e.py`)

- Subprocess, no network: `--help`, live store refused before network, bad amount refused, empty audit list.
- Live (needs `SHOPIFY_ACCESS_TOKEN`, `SHOPIFY_STORE` in `test_stores`): status, order list. Read-only.

## Part 2: results

```
```
