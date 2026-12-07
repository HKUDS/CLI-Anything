---
name: "cli-anything-stripe"
description: >-
  Stripe CLI for agents. Create products, prices and payment links, refund payments, cancel subscriptions, read MRR and churn. Test mode by default, live needs --live, refunds capped and audited. Use when a task involves selling via Stripe, refunds, or revenue numbers.
---

# cli-anything-stripe

Stripe REST API wrapped as a CLI. JSON output with `--json`. Never takes card numbers. Buyers pay on Stripe-hosted payment links.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=stripe/agent-harness
export STRIPE_API_KEY=sk_test_...   # or rk_test_... restricted key
```

## Rules for agents

- Always put `--json` right after the command name: `cli-anything-stripe --json <group> <cmd>`.
- Run any write with `--dry-run` first. Show the user the output. Then run it for real.
- `report mrr` `skipped_items` non-empty → tell the user MRR leaves out metered / tiered prices.
- `refund create` and `subscription cancel` need `--yes`. Only add `--yes` after the user agreed to that exact amount or subscription.
- Live key → command fails unless `--live`. Don't add `--live` on your own. Ask the user.
- Amounts are human (`--amount 9.99`), not cents. Zero-decimal currencies (JPY, VND, KRW...) take whole numbers.
- Errors: exit code 1 + `{"error": "...", "type": "..."}` on stdout. `GuardError` = blocked by safety rule. Read the message, don't retry blindly.
- Write failed with a network error / 5xx / timeout → re-run the exact same command within 23h. It reuses that attempt's idempotency key, so Stripe won't do it twice. After 23h the re-run is refused (any write, not only refunds) until the attempt is settled with `audit resolve`.
- Write succeeded → don't re-run it. A re-run is a new write (2nd refund, 2nd product).
- A timed-out refund keeps counting against `daily_refund_cap` until a retry settles it.
- Error says `audit resolve --key K`: an earlier write has no known outcome (for a refund: any earlier refund of the same charge, even with another amount). Ask the user to check the Stripe dashboard (e.g. `product list`, `refund list`). Run `audit resolve --key K --outcome ok|failed` only with their answer.
- Error says `already succeeded`: that `--idempotency-key` was used for a refund over 23h ago. Don't retry with it. Check `refund list`.

## Commands

```bash
cli-anything-stripe --json status                                   # mode, balance

cli-anything-stripe --json product create --name "Pro plan" [--description TEXT]
cli-anything-stripe --json product list [--all] [--limit 20]
cli-anything-stripe --json product get prod_123
cli-anything-stripe --json product archive prod_123

cli-anything-stripe --json price create --product prod_123 --amount 9.99 --currency usd [--interval month|year|week|day] [--interval-count 1]
cli-anything-stripe --json price list [--product prod_123]

cli-anything-stripe --json payment-link create --price price_456 [--quantity 1]
cli-anything-stripe --json payment-link list
cli-anything-stripe --json payment-link deactivate plink_789

cli-anything-stripe --json customer list [--email a@b.com]
cli-anything-stripe --json customer get cus_123

cli-anything-stripe --json subscription list [--status active|past_due|trialing|canceled|all] [--customer cus_123]
cli-anything-stripe --json subscription cancel sub_123 [--at-period-end] --yes

cli-anything-stripe --json invoice list [--customer cus_123] [--status open|paid|...]

cli-anything-stripe --json refund create --payment-intent pi_123 [--amount 5.00] [--reason requested_by_customer] [--idempotency-key KEY] --yes
cli-anything-stripe --json refund create --charge ch_123 --yes
cli-anything-stripe --json refund list

cli-anything-stripe --json report mrr                 # {"mrr": {"usd": 150000}, "display": {...}, "skipped_items": {"metered": 2}}
cli-anything-stripe --json report churn --days 30     # {"canceled", "active", "rate", "lost_mrr", ...}

cli-anything-stripe --json audit list [--limit 50]
cli-anything-stripe --json audit resolve --key KEY --outcome ok|failed [--id re_123]   # KEY = idempotency_key or audit_key (DELETE rows)
```

Global flags: `--json`, `--live`. Every write takes `--dry-run`. List commands take `--limit` (default 20).

## Workflows

Sell a monthly plan:

```bash
cli-anything-stripe --json product create --name "Pro plan"
cli-anything-stripe --json price create --product <prod_id> --amount 19 --currency usd --interval month
cli-anything-stripe --json payment-link create --price <price_id>    # give "url" to the buyer
```

Refund a customer:

```bash
cli-anything-stripe --json refund create --payment-intent pi_123 --dry-run   # check amount_display
cli-anything-stripe --json refund create --payment-intent pi_123 --yes
```

Monthly check:

```bash
cli-anything-stripe --json report mrr
cli-anything-stripe --json report churn --days 30
cli-anything-stripe --json subscription list --status past_due
```

## Refund caps

`~/.cli-anything-stripe/config.json`, minor units:

```json
{"max_refund": {"usd": 5000}, "daily_refund_cap": {"usd": 20000}}
```

Live refunds blocked until both caps set for the currency. Test mode: caps optional, enforced if set.

## MRR notes

Counts active + past_due. Skips trialing. Ignores discounts and tax. Per currency, no conversion.
