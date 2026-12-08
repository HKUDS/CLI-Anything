# cli-anything-hetzner

Hetzner Cloud servers from the shell, built for agents. Compare prices, create, list, delete, see what the fleet costs per month. JSON on every command.

Hetzner has no sandbox. Every create costs real money, so creates need a budget in config plus `--yes`.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=hetzner/agent-harness
```

Python 3.10+. Deps: click, requests, prompt-toolkit.

## Setup

Token: Hetzner Console → project → Security → API Tokens.

```bash
export HCLOUD_TOKEN=...
mkdir -p ~/.cli-anything-hetzner
echo '{"max_server_monthly": "10.00", "monthly_budget": "50.00"}' > ~/.cli-anything-hetzner/config.json
cli-anything-hetzner --json status
```

Amounts in the project's currency, with VAT. Token read from env only.

## Launch a server

```bash
cli-anything-hetzner --json server-type list --location nbg1 --arch x86     # cheapest first
cli-anything-hetzner --json ssh-key list
cli-anything-hetzner --json server create web-1 --type cx22 --image ubuntu-24.04 --location nbg1 --ssh-key laptop --dry-run
cli-anything-hetzner --json server create web-1 --type cx22 --image ubuntu-24.04 --location nbg1 --ssh-key laptop --yes
```

## Commands

| Group | Commands |
|---|---|
| `status` | currency, VAT, server count, fleet cost, budget set? |
| `server-type` | `list [--location] [--arch] [--include-deprecated]` |
| `location`, `image`, `ssh-key` | `list` |
| `server` | `list [--label-selector]`, `create` (budget + `--yes`), `delete` (`--yes`) |
| `report` | `cost` (total, budget left, servers off but still billed) |
| `audit` | `list` |

No args → REPL.

## Safety

- Create refused until `max_server_monthly` + `monthly_budget` set. Fleet + new server must fit `monthly_budget`.
- `--max-monthly 6.00` per call.
- `--dry-run` on create and delete. Create dry run shows price and `allowed` / `blocked_by`.
- Retry after a timeout → Hetzner rejects duplicate name, CLI says check `server list`. No second server.
- No `--ssh-key` → Hetzner returns a root password. CLI writes it to `~/.cli-anything-hetzner/secrets/<name>.root_password` (0600), never prints it. Windows: refused, pass `--ssh-key`.
- Every write logged to `~/.cli-anything-hetzner/audit.jsonl`: a `pending` row before the call, then `ok`, `failed` or `unknown`. Fleet read, budget check and create run under one lock. `CLI_ANYTHING_HETZNER_HOME` moves config, secrets, log.

## Tests

```bash
cd hetzner/agent-harness
pip install -e ".[dev]"
python3 -m pytest cli_anything/hetzner/tests/ -v                                     # offline
HCLOUD_TOKEN=... python3 -m pytest cli_anything/hetzner/tests/test_full_e2e.py -v -s   # + read-only real API
HCLOUD_TOKEN=... CLI_ANYTHING_HETZNER_E2E_SPEND=1 python3 -m pytest cli_anything/hetzner/tests/test_full_e2e.py -v -s   # + create/delete, ~0.01 EUR
```

Details: [HETZNER.md](../../HETZNER.md), [tests/TEST.md](tests/TEST.md).
