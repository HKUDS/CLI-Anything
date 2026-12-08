# WooCommerce harness: SOP

## What it wraps

WooCommerce REST API v3, `{store}/wp-json/wc/v3`. HTTP Basic with a consumer key and secret, HTTPS only (keys in a query string land in logs, plain HTTP sends them in clear). Plain `requests`.

Phase 4 (storefronts) of [HKUDS/CLI-Anything#791](https://github.com/HKUDS/CLI-Anything/issues/791).

| Command | Call | Guard |
|---|---|---|
| `status` | `GET /settings/general/woocommerce_currency` | read |
| `product list` | `GET /products`, paged (same `per_page` on every page, max 100, `X-WP-TotalPages`) | read |
| `order list`, `order get` | `GET /orders`, `GET /orders/{id}` | read |
| `order complete` | `PUT /orders/{id}` `{"status": "completed"}` | `--yes` |
| `order note` | `POST /orders/{id}/notes` | `--customer` (emails buyer): `--yes` |
| `refund create` | `POST /orders/{id}/refunds` | `--yes`, caps |
| `checkout-link create` | `POST /orders` pending, unpaid → `payment_url` | live: `--yes` |

Key permissions: Read/Write.

## Money rules (`core/storeguard.py`, same file in shopify, medusa)

- No sandbox in WooCommerce. A store host in `test_stores` (config) is test, any other is live. Live → every command needs `--live`. Use a staging site with your gateway in test mode as the test store.
- `--dry-run` on every write: exact body, amount, currency, `allowed` / `blocked_by`. Sends nothing.
- `--yes` for refund, complete, customer note, and any live write.
- Caps: `max_refund`, `daily_refund_cap` per currency, decimal strings. Live refund without caps for its currency → refused.

```json
{"test_stores": ["staging.example.com"], "max_refund": {"USD": "50.00"}, "daily_refund_cap": {"USD": "200.00"}}
```

- WooCommerce takes no idempotency key. The open-attempt rule is the only guard against a double refund: under a file lock, refused while any write in the same mode has no known outcome. Network error, 5xx, non-JSON reply → `unknown`, every write in that mode refused until `audit resolve`. 4xx with a JSON error → `failed`.

## Refunds (`core/refunds.py`)

Left = order `total` - every refund already on the order. Only `processing`, `completed`, `on-hold` orders. Amount over what is left → refused before any write.

Default: `api_refund: true`, the payment gateway sends money back. `--manual`: `api_refund: false`, WooCommerce records the refund, no money moves (cash, bank transfer). Always `api_restock: false`: money only.

Reply `refunded_payment` says whether the gateway refunded.

## Checkout links

Pending, unpaid order with the line items; buyer pays on the store's own checkout. `payment_url` read from the reply. The REST docs don't list it: if the store sends none, the order still exists and the output says so (`warning`).

## Threat model

Protects one person or agent against: a live store by accident, refunding more than intended or than is left, a retry that refunds twice (no idempotency keys here), a loop that refunds too much in a day, a key leak.

Assumes one `CLI_ANYTHING_WOOCOMMERCE_HOME` per store, the audit log only written by this CLI, and the gateway configured right in WooCommerce. Out of scope: line-item refunds and restock, order edits, product writes, the Order Fulfillments feature (needs a flag on the store), several machines sharing one cap. WordPress user roles on the key are the backstop.

## Errors

`{"error", "type", "code", "retryable"}`, exit 1. `GuardError` = safety rule. `retryable: true` only on reads.

A write that gets a redirect (3xx) is not followed: `requests` would resend a POST as a GET. Recorded as failed, code `redirect`. Set `WOOCOMMERCE_URL` to the address in the error.

## Layout

```
woocommerce/agent-harness/
  WOOCOMMERCE.md
  setup.py
  cli_anything/woocommerce/
    woocommerce_cli.py   commands, _write, REPL
    core/client.py       HTTPS check, Basic auth, paging, write outcomes
    core/refunds.py      what is left on an order
    core/storeguard.py   mode, caps, attempts, audit, lock (same file in every storefront harness)
    utils/repl_skin.py   unmodified plugin copy
    skills/SKILL.md
    tests/
```
