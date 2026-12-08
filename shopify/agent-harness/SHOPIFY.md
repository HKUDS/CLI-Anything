# Shopify harness: SOP

## What it wraps

Shopify Admin GraphQL API, `POST https://{store}/admin/api/2026-10/graphql.json`, header `X-Shopify-Access-Token`. Plain `requests`. Version pinned: Shopify moves a retired version forward without asking.

Phase 4 (storefronts) of [HKUDS/CLI-Anything#791](https://github.com/HKUDS/CLI-Anything/issues/791).

| Command | Call | Guard |
|---|---|---|
| `status` | `shop { name currencyCode }` | read |
| `product list` | `products` + variants, paged | read |
| `order list`, `order get` | `orders`, `order` with transactions, fulfillment orders | read |
| `order fulfill` | `fulfillmentCreate`, every OPEN / IN_PROGRESS fulfillment order | `--yes` |
| `refund create` | `refundCreate @idempotent(key:)`, one parent payment | `--yes`, caps |
| `checkout-link create` | `draftOrderCreate` → `invoiceUrl` | live: `--yes` |

Scopes: `read_products`, `read_orders`, `write_orders`, `write_draft_orders`, `write_merchant_managed_fulfillment_orders`. Orders older than 60 days need `read_all_orders`.

## Money rules (`core/storeguard.py`, same file in woocommerce, medusa)

- Test or live. Shopify has no test key. A store in `test_stores` (config) is test, any other is live. Live → every command needs `--live`. Use a development store with the Bogus Gateway as your test store.
- `--dry-run` on every write: shows the exact input, amount, currency, target payment, and `allowed` / `blocked_by`. Sends nothing.
- `--yes` for refund and fulfill, and for any live write.
- Caps from config, decimal strings per currency. Live refund with no cap for its currency → refused.

```json
{"test_stores": ["dev-shop.myshopify.com"], "max_refund": {"USD": "50.00"}, "daily_refund_cap": {"USD": "200.00"}}
```

- One rule for every write, under a file lock: refused while an attempt in the same mode has no known outcome. Else `pending` audit row (fsynced), call, outcome row. Network error, 5xx, bad reply, GraphQL error during execution → `unknown`: blocks every write in that mode until a human checks the admin and runs `audit resolve --key K --outcome ok|failed`. `userErrors`, 4xx, `THROTTLED` / `ACCESS_DENIED` / parse errors → `failed`, nothing happened.
- Idempotency: refunds send the attempt key in `@idempotent(key:)`. Shopify remembers it 24 h. The CLI never retries by itself, so the key guards the network layer, not the agent.
- Daily refund total: attempts first sent this UTC day, open and ok count, failed doesn't.
- Audit log unreadable → no write sent.

## Refunds (`core/refunds.py`)

Shopify refunds against a parent payment (successful `SALE` or `CAPTURE`). Left on a parent = its amount - successful `REFUND`s that point at it. First parent with enough left is used. More than any single parent has → refused (split it, each part is its own guarded refund). A refund without a parent, a missing amount, a second currency → refused: can't tell what is left. Order paid in another currency than the shop's (`presentmentCurrencyCode`) → refused: Shopify takes the refund amount in that currency, and caps are in shop currency. Refund those in Shopify admin. Money only, no restock, no line items.

## Nested lists

Shopify returns nested lists one page at a time. The CLI never reads a cut list as whole:

- `transactions` (plain list, max 250 read): a full read → refund refused, can't vouch for what is left.
- `fulfillmentOrders` (100 per read): more → `order fulfill` refused, a partial fulfill would report ok with some left open.
- `lineItems` (250): more → `order get` lists `lineItems` in `truncated`.
- `variants` (100 per product): more → `variants_truncated: true` and `variants_count` on that product.

## Threat model

Protects one person or agent running the CLI against: a live store by accident, refunding more than intended or more than paid, a retry that refunds twice, a loop that refunds too much in a day, a token leak.

Assumes one `CLI_ANYTHING_SHOPIFY_HOME` per store and the audit log only written by this CLI. Hand edits or a deleted log reset caps and open attempts.

Out of scope: restock and line-item refunds, refunds split over several payments, store credit, returns, exchanges, order edits, product writes, more than one machine sharing one cap. Shopify staff permissions are the backstop.

## Errors

`{"error", "type", "code", "retryable"}`, exit 1. `GuardError` = safety rule. `retryable: true` only on reads (network, 5xx, 429, THROTTLED).

## Layout

```
shopify/agent-harness/
  SHOPIFY.md
  setup.py
  cli_anything/shopify/
    shopify_cli.py       commands, _write, REPL
    core/client.py       GraphQL, read errors, write outcomes, paging
    core/refunds.py      parent payment, what is left
    core/storeguard.py   mode, caps, attempts, audit, lock (same file in every storefront harness)
    utils/repl_skin.py   unmodified plugin copy
    skills/SKILL.md
    tests/
```
