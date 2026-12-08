# cli-anything-shopify

Shopify store from the shell, built for agents. Products, orders, fulfillment, refunds, buyer checkout links. JSON on every command.

Test store by default. Any store not listed as a test store needs `--live`. Refunds and fulfillments need `--yes`, refunds are capped, every write is logged.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=shopify/agent-harness
```

Python 3.10+. Deps: click, requests, prompt-toolkit.

## Setup

Shopify admin → Settings → Apps → Develop apps → create app → Admin API scopes (`read_products`, `read_orders`, `write_orders`, `write_draft_orders`, `write_merchant_managed_fulfillment_orders`) → install → copy the Admin API access token.

```bash
export SHOPIFY_STORE=dev-shop.myshopify.com
export SHOPIFY_ACCESS_TOKEN=shpat_...
mkdir -p ~/.cli-anything-shopify
echo '{"test_stores": ["dev-shop.myshopify.com"]}' > ~/.cli-anything-shopify/config.json
cli-anything-shopify --json status
```

Token read from env only. Never written to disk.

## Commands

| Group | Commands |
|---|---|
| `status` | store, currency, mode, open attempts |
| `product` | `list [--query]` |
| `order` | `list [--query]`, `get ID`, `fulfill ID [--tracking-number] [--notify]` (needs `--yes`) |
| `refund` | `create ORDER --amount 10.00 [--note]` (needs `--yes`) |
| `checkout-link` | `create --variant ID [--quantity N] [--email]` |
| `audit` | `list`, `resolve --key K --outcome ok\|failed` |

No args → REPL.

## Safety

- `--dry-run` on every write.
- Caps in `~/.cli-anything-shopify/config.json`: `{"max_refund": {"USD": "50.00"}, "daily_refund_cap": {"USD": "200.00"}}`. Live refunds refused without them.
- Timeout or 5xx on a write → every write refused until `audit resolve`. The CLI never retries a write.
- Refunds carry an idempotency key.

## Tests

```bash
cd shopify/agent-harness
pip install -e ".[dev]"
python3 -m pytest cli_anything/shopify/tests/ -v
SHOPIFY_STORE=... SHOPIFY_ACCESS_TOKEN=... python3 -m pytest cli_anything/shopify/tests/test_full_e2e.py -v -s
```

Details: [SHOPIFY.md](../../SHOPIFY.md), [tests/TEST.md](tests/TEST.md).
