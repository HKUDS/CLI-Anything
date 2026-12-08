# Tests: cli-anything-medusa

## Part 1: plan

### Unit (`test_core.py`)

Fake HTTP session. No network, no key, no backend.

- `core/refunds.py`: picks first payment with enough left (captured - refunded), over any one payment → refused naming the max, uncaptured payment has nothing, missing payment collections / amounts / currency, payment in another currency → refused.
- `core/client.py`: `Basic` auth header, `/admin` base, offset paging by `count`, write outcomes (4xx JSON → failed; 5xx, non-JSON, network → unknown).
- CLI: backend URL (https, http only for localhost, no path, no user info), live backend needs `--live`, refund body (number amount, int when whole, note, `idempotency_key` = audit key), order fetched with payments, dry run sends nothing, refund needs `--yes`, timeout blocks every write naming the key, daily cap, live refund needs caps, fulfill body (items, location, no_notification), bad `--item` refused before any call, bad order id refused, read error never shows the key.

Checked by breaking rules on purpose (planner ignores what is left, currency check off, no idempotency key, URL scheme check off, 5xx read as failed, item quantity check off): each fails tests.

### E2E (`test_full_e2e.py`)

- Subprocess, no network: `--help`, live backend refused before network, bad amount refused, empty audit list.
- Live (needs `MEDUSA_API_KEY`, `MEDUSA_URL` host in `test_stores`): status, order list. Read-only.

## Part 2: results

```
```
