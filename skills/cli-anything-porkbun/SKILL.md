---
name: "cli-anything-porkbun"
description: >-
  Porkbun domain CLI for agents. Check prices and availability, register and renew domains from account credit, toggle auto-renew, forecast renewal spend. Sandbox keys by default, live needs --live, every purchase quoted by Porkbun first, capped and audited. Use when a task involves buying, renewing, or budgeting domains.
---

# cli-anything-porkbun

Porkbun API v3 as a CLI. JSON with `--json`. Pays from Porkbun account credit. Never takes card data.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=porkbun/agent-harness
export PORKBUN_API_KEY=pk1_sb_...          # sandbox: fake credit, no charges
export PORKBUN_SECRET_API_KEY=sk1_sb_...
```

## Rules for agents

- Put `--json` right after the command name.
- Before any `register` or `renew`: run it with `--dry-run`, show the user `cost_display`, get a yes for that exact amount. Then run with `--yes`.
- Dry run `allowed: false` → read `blocked_by` (usually caps missing in config). Ask the user to set caps. Don't edit them yourself.
- Pass `--max-price` with the amount the user agreed to. CLI refuses anything higher.
- Live key → fails without `--live`. Don't add `--live` yourself. Ask.
- `domain check` limit: 10 per 10 s. Batch ideas, don't loop fast.
- Errors: exit 1 + `{"error", "type", "code", "retryable"}`. `retryable: true` on a read (`check`, `list`, `price`) → wait, retry. `GuardError` → safety rule, read message, don't retry.
- Purchase or auto-renew failed with a network error / 5xx / timeout → don't re-run it. Porkbun may have done it. Every later write in that mode is refused until the attempt is settled (rule below).
- Purchase succeeded → don't re-run it. A re-run buys again (e.g. a 2nd renewal year).
- Error says `audit resolve --key K`: an earlier purchase or auto-renew change has no known outcome. Ask the user to check their Porkbun account. Run `audit resolve --key K --outcome ok|failed` only with their answer.

## Commands

```bash
cli-anything-porkbun --json status                                   # keys valid, mode, scopes
cli-anything-porkbun --json price list [--tld com,dev,io]            # public prices, no keys
cli-anything-porkbun --json domain check NAME                        # available, price_cents, renewal_cents, premium
cli-anything-porkbun --json domain list [--expiring-within-days 60]
cli-anything-porkbun --json domain register NAME [--max-price 15.00] [--no-whois-privacy] [--dry-run] [--yes]
cli-anything-porkbun --json domain renew NAME [--max-price 15.00] [--dry-run] [--yes]
cli-anything-porkbun --json domain auto-renew NAME on|off [--dry-run]
cli-anything-porkbun --json report renewals [--days 365]             # total_cents, auto_renew_cents, per domain
cli-anything-porkbun --json audit list [--limit 50]
cli-anything-porkbun --json audit resolve --key KEY --outcome ok|failed [--order-id N]
```

Global: `--json`, `--live`. Amounts in: USD like `15.00`. Amounts out: `*_cents` ints + `*_display` strings.

## Workflows

Find and buy a name:

```bash
cli-anything-porkbun --json price list --tld com,dev,app         # cheapest TLD
cli-anything-porkbun --json domain check myproject.dev
cli-anything-porkbun --json domain register myproject.dev --max-price 15 --dry-run
# user agrees to cost_display
cli-anything-porkbun --json domain register myproject.dev --max-price 15 --yes
```

Yearly budget:

```bash
cli-anything-porkbun --json report renewals --days 365
cli-anything-porkbun --json domain auto-renew old-side-project.com off
```

## Caps

`~/.cli-anything-porkbun/config.json`, cents:

```json
{"max_order_cents": 2000, "daily_spend_cap_cents": 5000}
```

Live purchases blocked until both set. Sandbox: optional, enforced if set. Porkbun also enforces its own monthly API spend limit ($100 default).
