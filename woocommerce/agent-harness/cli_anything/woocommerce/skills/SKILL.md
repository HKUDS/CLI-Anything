---
name: "cli-anything-woocommerce"
description: >-
  WooCommerce store CLI for agents. List products and orders, complete orders, add tracking notes, refund through the payment gateway, make buyer payment links. Test store by default, live needs --live, refunds capped, every write audited. Use when a task involves a WooCommerce order, refund, shipment note, or selling a product by link.
---

# cli-anything-woocommerce

WooCommerce REST API v3 as a CLI. JSON with `--json`. Never takes card data: buyers pay on the store's checkout.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=woocommerce/agent-harness
export WOOCOMMERCE_URL=https://staging.example.com
export WOOCOMMERCE_KEY=ck_... WOOCOMMERCE_SECRET=cs_...
```

## Rules for agents

- Put `--json` right after the command name.
- Before `refund create`, `order complete`, `order note --customer`: run with `--dry-run`, show the user what goes out. Get a yes for that exact amount or order. Then `--yes`.
- Refunds go back through the gateway by default. `--manual` only when the user says the money went back another way.
- Error asks for `--live` → live store. Don't add `--live` yourself. Ask.
- `allowed: false` → read `blocked_by`. Caps missing → ask the user. Don't edit config yourself.
- Write failed with a network error / 5xx → don't re-run. WooCommerce has no idempotency: a re-run can refund twice. Every write is refused until `audit resolve`. Ask the user to check the order in wp-admin, then resolve with their answer.
- `checkout-link` `warning` → no `payment_url` from the store. Tell the user the order id.

## Commands

```bash
cli-anything-woocommerce --json status
cli-anything-woocommerce --json product list [--status publish] [--search shirt]
cli-anything-woocommerce --json order list [--status processing]
cli-anything-woocommerce --json order get 7
cli-anything-woocommerce --json order complete 7 --dry-run|--yes
cli-anything-woocommerce --json order note 7 --text "UPS 1Z..." [--customer --yes]
cli-anything-woocommerce --json refund create 7 --amount 10.00 [--reason late] [--manual] --dry-run|--yes
cli-anything-woocommerce --json checkout-link create --product 12 [--quantity 2] [--email buyer@x.com]
cli-anything-woocommerce --json audit list
cli-anything-woocommerce --json audit resolve --key KEY --outcome ok|failed [--id 99]
```
