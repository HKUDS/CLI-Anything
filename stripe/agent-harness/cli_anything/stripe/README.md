# cli-anything-stripe

Stripe from the shell, built for agents. Create products and prices, get a payment link, refund, cancel subscriptions, read MRR and churn. JSON on every command.

Test mode by default. Live key needs `--live`. Refunds capped and logged. No command takes card numbers.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=stripe/agent-harness
```

Python 3.10+. Deps: click, requests, prompt-toolkit.

## Setup

Key from https://dashboard.stripe.com/test/apikeys. Restricted key (`rk_test_...`) with only needed permissions is better than a full secret key.

```bash
export STRIPE_API_KEY=sk_test_...
cli-anything-stripe --json status
```

Key read from env only. Never written to disk.

## Sell something in 3 commands

```bash
cli-anything-stripe --json product create --name "Pro plan"
# -> {"id": "prod_123", ...}
cli-anything-stripe --json price create --product prod_123 --amount 9.99 --currency usd --interval month
# -> {"id": "price_456", "unit_amount": 999, ...}
cli-anything-stripe --json payment-link create --price price_456
# -> {"url": "https://buy.stripe.com/...", ...}
```

Send the URL to the buyer. They pay on Stripe's page.

## Commands

| Group | Commands |
|---|---|
| `status` | mode + balance |
| `product` | `create`, `list`, `get`, `archive` |
| `price` | `create`, `list` |
| `payment-link` | `create`, `list`, `deactivate` |
| `customer` | `list`, `get` |
| `subscription` | `list`, `cancel` (needs `--yes`) |
| `invoice` | `list` |
| `refund` | `create` (needs `--yes`, capped), `list` |
| `report` | `mrr`, `churn --days N` |
| `audit` | `list` |

No args → REPL.

## Safety

- `--dry-run` on every write. Shows the request. Sends nothing.
- `--live` required for `sk_live_` / `rk_live_` keys. In live mode every write needs `--yes`.
- Refund caps in `~/.cli-anything-stripe/config.json` (minor units):
  ```json
  {"max_refund": {"usd": 5000}, "daily_refund_cap": {"usd": 20000}}
  ```
  Live refunds refused until caps set for that currency.
- Timeout or 5xx → outcome unknown → every write in that mode refused until you check Stripe and run `audit resolve`. The CLI never retries by itself, so it never writes twice. Rule: `core/attempts.py`.
- Every write logged to `~/.cli-anything-stripe/audit.jsonl`. Read with `audit list`, settle an unknown outcome with `audit resolve`.
- `CLI_ANYTHING_STRIPE_HOME` moves config + audit log.

## Tests

```bash
cd stripe/agent-harness
pip install -e ".[dev]"
python3 -m pytest cli_anything/stripe/tests/ -v
STRIPE_API_KEY=sk_test_... python3 -m pytest cli_anything/stripe/tests/test_full_e2e.py -v   # real test mode
```

Details: [STRIPE.md](../../STRIPE.md), [tests/TEST.md](tests/TEST.md).
