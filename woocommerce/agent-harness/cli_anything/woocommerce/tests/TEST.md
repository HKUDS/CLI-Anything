# Tests: cli-anything-woocommerce

## Part 1: plan

### Unit (`test_core.py`)

Fake HTTP session. No network, no keys, no store.

- `core/refunds.py`: left after earlier refunds (negative totals), over what is left → refused, pending / refunded order refused, missing total / refunds / currency, bad refund total → refused.
- `core/client.py`: paging via `X-WP-TotalPages`, `per_page` 100, Basic auth, write outcomes (4xx JSON → failed; 5xx, non-JSON, network → unknown), read error never shows keys.
- CLI: store URL must be https with no user info or query, live store needs `--live`, status, refund body (`api_refund` true, `api_restock` false, reason), `--manual`, refund dry run shows `blocked_by` and sends nothing, refund needs `--yes`, 5xx blocks every write naming the key until `audit resolve`, refund over what is left refused before any write, live refund needs caps, complete only from processing / on-hold, customer note needs `--yes` and private note doesn't, checkout link body (pending, unpaid) + `payment_url`, missing `payment_url` → warning, bad ids refused before any call.

Checked by breaking rules on purpose (over-left check off, status check off, refund restocks and ignores `--manual`, https check off, 5xx read as failed, customer note without `--yes`): each fails tests.

### E2E (`test_full_e2e.py`)

- Subprocess, no network: `--help`, live store refused before network, bad amount refused, empty audit list.
- Live (needs `WOOCOMMERCE_KEY`, `WOOCOMMERCE_SECRET`, `WOOCOMMERCE_URL` host in `test_stores`): status, order list. Read-only.

## Part 2: results

```
```
