---
name: "cli-anything-shopify"
description: >-
  Shopify store CLI for agents. List products and orders, fulfill orders with tracking, refund payments, make buyer checkout links (draft order invoice URL). Test store by default, live needs --live, refunds capped and idempotent, every write audited. Use when a task involves a Shopify order, refund, shipment, or selling a product by link.
---

# cli-anything-shopify

Shopify Admin GraphQL as a CLI. JSON with `--json`. Never takes card data: buyers pay on Shopify's checkout.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=shopify/agent-harness
export SHOPIFY_STORE=dev-shop.myshopify.com
export SHOPIFY_ACCESS_TOKEN=shpat_...
```

## Rules for agents

- Put `--json` right after the command name.
- Before `refund create` or `order fulfill`: run with `--dry-run`, show the user amount, currency, order, `blocked_by`. Get a yes for that exact amount. Then `--yes`.
- Error asks for `--live` → the store is live. Don't add `--live` yourself. Ask.
- `allowed: false` → read `blocked_by`. Caps missing → ask the user to set them. Don't edit config yourself.
- Refund or fulfill failed with network error / timeout → don't re-run. Shopify may have done it. Every write is refused until `audit resolve`.
- Error says `audit resolve --key K` → ask the user to check the order in Shopify admin. Resolve only with their answer.
- Refund succeeded → don't re-run. A re-run refunds again.
- Refund refused with "Multi-currency" → the buyer paid in another currency. Tell the user to refund in Shopify admin.
- `retryable: true` on a read → wait, retry once.
- `order get` `truncated` not empty, or a product with `variants_truncated: true` → the list is cut. Say so; don't treat it as all of them.

## Commands

```bash
cli-anything-shopify --json status
cli-anything-shopify --json product list [--query "status:active"] [--limit 50]
cli-anything-shopify --json order list [--query "financial_status:paid"]
cli-anything-shopify --json order get 1001
cli-anything-shopify --json order fulfill 1001 [--tracking-number 1Z...] [--tracking-company UPS] [--notify] --dry-run|--yes
cli-anything-shopify --json refund create 1001 --amount 10.00 [--note "late"] --dry-run|--yes
cli-anything-shopify --json checkout-link create --variant 4455 [--quantity 2] [--email buyer@x.com]
cli-anything-shopify --json audit list
cli-anything-shopify --json audit resolve --key KEY --outcome ok|failed [--id gid://...]
```

Ids: number or `gid://shopify/Order/1001`. Amounts: shop currency, major units (`10.00`).

## Workflows

Refund part of an order:

```bash
cli-anything-shopify --json order get 1001                       # transactions, what was paid
cli-anything-shopify --json refund create 1001 --amount 10 --dry-run
# user agrees to 10.00 USD on that payment
cli-anything-shopify --json refund create 1001 --amount 10 --yes
```

Sell one item by link:

```bash
cli-anything-shopify --json product list --query "title:Ebook"
cli-anything-shopify --json checkout-link create --variant 4455     # result.invoice_url → send to buyer
```
