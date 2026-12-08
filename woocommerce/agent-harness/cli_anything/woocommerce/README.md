# cli-anything-woocommerce

WooCommerce store from the shell, built for agents. Products, orders, complete, notes, refunds, buyer payment links. JSON on every command.

Test store by default. Any store not listed as a test store needs `--live`. Refunds need `--yes`, are capped, every write is logged.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=woocommerce/agent-harness
```

Python 3.10+. Deps: click, requests, prompt-toolkit.

## Setup

WooCommerce → Settings → Advanced → REST API → Add key (Read/Write).

```bash
export WOOCOMMERCE_URL=https://staging.example.com
export WOOCOMMERCE_KEY=ck_...
export WOOCOMMERCE_SECRET=cs_...
mkdir -p ~/.cli-anything-woocommerce
echo '{"test_stores": ["staging.example.com"]}' > ~/.cli-anything-woocommerce/config.json
cli-anything-woocommerce --json status
```

HTTPS only. Keys read from env only. Never written to disk.

## Commands

| Group | Commands |
|---|---|
| `status` | store, currency, mode, open attempts |
| `product` | `list [--status] [--search]` |
| `order` | `list [--status]`, `get ID`, `complete ID` (`--yes`), `note ID --text T [--customer]` |
| `refund` | `create ORDER --amount 10.00 [--reason] [--manual]` (`--yes`) |
| `checkout-link` | `create --product ID [--quantity N] [--email]` |
| `audit` | `list`, `resolve --key K --outcome ok\|failed` |

No args → REPL.

## Safety

- `--dry-run` on every write.
- Caps in `~/.cli-anything-woocommerce/config.json`: `{"max_refund": {"USD": "50.00"}, "daily_refund_cap": {"USD": "200.00"}}`. Live refunds refused without them.
- WooCommerce has no idempotency keys. Timeout or 5xx on a write → every write refused until `audit resolve`. The CLI never retries a write.

## Tests

```bash
cd woocommerce/agent-harness
pip install -e ".[dev]"
python3 -m pytest cli_anything/woocommerce/tests/ -v
WOOCOMMERCE_URL=https://... WOOCOMMERCE_KEY=... WOOCOMMERCE_SECRET=... python3 -m pytest cli_anything/woocommerce/tests/test_full_e2e.py -v -s
```

Details: [WOOCOMMERCE.md](../../WOOCOMMERCE.md), [tests/TEST.md](tests/TEST.md).
