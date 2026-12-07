# cli-anything-porkbun

Porkbun domains from the shell, built for agents. Check price, register, renew, toggle auto-renew, forecast renewal spend. JSON on every command.

Sandbox keys by default. Live key needs `--live`. Purchases quoted by Porkbun first, capped, logged.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=porkbun/agent-harness
```

Python 3.10+. Deps: click, requests, prompt-toolkit.

## Setup

Keys from https://porkbun.com/account/api. Sandbox keys (`pk1_sb_...` / `sk1_sb_...`) hit the same API with fake credit. No real registry, no charges.

```bash
export PORKBUN_API_KEY=pk1_sb_...
export PORKBUN_SECRET_API_KEY=sk1_sb_...
cli-anything-porkbun --json status
```

Keys read from env only. Never written to disk.

Live buying also needs on Porkbun's side: verified email + phone, account credit, API access opted in for renewals. Porkbun caps API spend at $100/month by default.

## Buy a domain

```bash
cli-anything-porkbun --json domain check myproject.dev
cli-anything-porkbun --json domain register myproject.dev --max-price 15 --dry-run   # Porkbun's quote
cli-anything-porkbun --json domain register myproject.dev --max-price 15 --yes
```

## Commands

| Group | Commands |
|---|---|
| `status` | keys valid, mode, scopes |
| `price` | `list [--tld com,dev]` (no keys needed) |
| `domain` | `check`, `list`, `register` (needs `--yes`), `renew` (needs `--yes`), `auto-renew on\|off` |
| `report` | `renewals [--days 365]` |
| `audit` | `list` |

No args → REPL.

## Safety

- Every purchase asks Porkbun for a `dryRun` quote first. Quote cost = the cost sent. No guessing.
- `--dry-run` stops after the quote. `--yes` required to buy.
- `--max-price 15.00` refuses quotes above it.
- Caps in `~/.cli-anything-porkbun/config.json` (cents):
  ```json
  {"max_order_cents": 2000, "daily_spend_cap_cents": 5000}
  ```
  Live purchases refused until both set.
- Premium names refused (Porkbun API can't buy them anyway).
- Timeout or 5xx → outcome unknown → every write in that mode refused until you check the account and run `audit resolve`. The CLI never retries by itself, so it never buys twice. A new command after a success is a new purchase. Rule: `core/attempts.py`.
- Every write logged to `~/.cli-anything-porkbun/audit.jsonl`. `CLI_ANYTHING_PORKBUN_HOME` moves it.

## Tests

```bash
cd porkbun/agent-harness
pip install -e ".[dev]"
python3 -m pytest cli_anything/porkbun/tests/ -v
PORKBUN_API_KEY=pk1_sb_... PORKBUN_SECRET_API_KEY=sk1_sb_... python3 -m pytest cli_anything/porkbun/tests/test_full_e2e.py -v -s
```

Details: [PORKBUN.md](../../PORKBUN.md), [tests/TEST.md](tests/TEST.md).
