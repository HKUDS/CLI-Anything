# cli-anything-medusa

Medusa v2 store from the shell, built for agents. Products, orders, fulfillment, refunds. JSON on every command.

Test backend by default. Any backend not listed as a test store needs `--live`. Refunds and fulfillments need `--yes`, refunds are capped and carry an idempotency key, every write is logged.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=medusa/agent-harness
```

Python 3.10+. Deps: click, requests, prompt-toolkit.

## Setup

Medusa Admin → Settings → Secret API Keys → create.

```bash
export MEDUSA_URL=http://localhost:9000
export MEDUSA_API_KEY=sk_...
mkdir -p ~/.cli-anything-medusa
echo '{"test_stores": ["localhost:9000"]}' > ~/.cli-anything-medusa/config.json
cli-anything-medusa --json status
```

HTTPS, or http for localhost. Key read from env only. Never written to disk.

## Commands

| Group | Commands |
|---|---|
| `status` | store, currencies, mode, open attempts |
| `product` | `list [--q]` |
| `order` | `list`, `get ID`, `fulfill ID --item ITEM:QTY [--location]` (`--yes`) |
| `refund` | `create ORDER --amount 10.00 [--note] [--reason-id]` (`--yes`) |
| `audit` | `list`, `resolve --key K --outcome ok\|failed` |

No args → REPL. No checkout link: Medusa has no hosted checkout.

## Safety

- `--dry-run` on every write.
- Caps in `~/.cli-anything-medusa/config.json`: `{"max_refund": {"USD": "50.00"}, "daily_refund_cap": {"USD": "200.00"}}`. Live refunds refused without them.
- Timeout or 5xx on a write → every write refused until `audit resolve`. The CLI never retries a write.
- Amounts in major units (`10.00`), as Medusa v2 stores prices. Try a small refund on a test backend first.

## Tests

```bash
cd medusa/agent-harness
pip install -e ".[dev]"
python3 -m pytest cli_anything/medusa/tests/ -v
MEDUSA_URL=... MEDUSA_API_KEY=... python3 -m pytest cli_anything/medusa/tests/test_full_e2e.py -v -s
```

Details: [MEDUSA.md](../../MEDUSA.md), [tests/TEST.md](tests/TEST.md).
