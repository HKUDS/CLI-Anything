---
name: "cli-anything-medusa"
description: >-
  Medusa v2 store CLI for agents. List products and orders, fulfill order items, refund captured payments. Test backend by default, live needs --live, refunds capped and idempotent, every write audited. Use when a task involves a Medusa order, refund, or fulfillment.
---

# cli-anything-medusa

Medusa v2 Admin API as a CLI. JSON with `--json`.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=medusa/agent-harness
export MEDUSA_URL=http://localhost:9000
export MEDUSA_API_KEY=sk_...
```

## Rules for agents

- Put `--json` right after the command name.
- Before `refund create` or `order fulfill`: run with `--dry-run`, show the user amount, currency, payment, items. Get a yes for that exact amount. Then `--yes`.
- Amounts in major units: `10.00` = ten dollars.
- Error asks for `--live` → live backend. Don't add `--live` yourself. Ask.
- `allowed: false` → read `blocked_by`. Caps missing → ask the user. Don't edit config yourself.
- Write failed with a network error / 5xx → don't re-run. Every write is refused until `audit resolve`. Ask the user to check the order in Medusa Admin, then resolve with their answer.
- No checkout links here. Medusa has no hosted checkout.

## Commands

```bash
cli-anything-medusa --json status
cli-anything-medusa --json product list [--q shirt]
cli-anything-medusa --json order list
cli-anything-medusa --json order get order_01...
cli-anything-medusa --json order fulfill order_01... --item ordli_01...:1 [--location sloc_01...] --dry-run|--yes
cli-anything-medusa --json refund create order_01... --amount 10.00 [--note late] --dry-run|--yes
cli-anything-medusa --json audit list
cli-anything-medusa --json audit resolve --key KEY --outcome ok|failed [--id pay_01...]
```
