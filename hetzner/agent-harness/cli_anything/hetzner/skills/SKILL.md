---
name: "cli-anything-hetzner"
description: >-
  Hetzner Cloud CLI for agents. Compare server prices, create, list and delete servers, report fleet monthly cost against a budget. No sandbox: creates need a budget config and --yes, root passwords go to a 0600 file. Use when a task involves launching, pricing, or cleaning up Hetzner servers.
---

# cli-anything-hetzner

Hetzner Cloud API as a CLI. JSON with `--json`. Token from `HCLOUD_TOKEN`.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=hetzner/agent-harness
export HCLOUD_TOKEN=...
```

## Rules for agents

- Every server costs real money. No test mode.
- Before `server create`: run it with `--dry-run`. Show the user `monthly_gross` + `currency` and `fleet_monthly_after`. Get a yes. Then `--yes`.
- `allowed: false` in dry run → read `blocked_by`. Budget missing → ask the user for limits, don't invent them.
- Pass `--max-monthly` with the price the user agreed to.
- Prefer `--ssh-key`. Without it the root password lands in a 0600 file, path in `root_password_file`. On Windows a create without `--ssh-key` is refused. Don't print or copy that file's contents.
- `server delete` destroys the disk. Dry run first, confirm the name with the user. Have the id → use `--id N`, not a bare number.
- Powered-off servers still bill. `report cost` → `off_but_billed`. Suggest delete, not power off, to save money.
- Create failed with "already exists" or "may have been created" → check `server list` before retrying. An earlier attempt may have worked. Never retry with a different name to get around it: that makes a second server.
- Errors: exit 1 + `{"error", "type", "code", "status"}`.

## Commands

```bash
cli-anything-hetzner --json status
cli-anything-hetzner --json server-type list [--location nbg1] [--arch x86|arm] [--include-deprecated]
cli-anything-hetzner --json location list
cli-anything-hetzner --json image list [--arch x86|arm]
cli-anything-hetzner --json ssh-key list
cli-anything-hetzner --json server list [--label-selector env=prod]
cli-anything-hetzner --json server create NAME --type cx22 --image ubuntu-24.04 --location nbg1 [--ssh-key laptop]... [--label k=v]... [--max-monthly 6.00] [--dry-run] [--yes]
cli-anything-hetzner --json server delete NAME | --id N [--dry-run] [--yes]
cli-anything-hetzner --json report cost      # rows carry labels
cli-anything-hetzner --json audit list [--limit 50]
```

Money out: decimal strings (`"4.51"`) + `currency`. Monthly = upper bound (Hetzner bills the lower of hourly vs monthly). Server `monthly_gross` includes its public IPv4. `server-type list` shows the type price only, so a new server costs that plus `ipv4_monthly_gross` (see `server create --dry-run`).

## Workflows

Cheapest box:

```bash
cli-anything-hetzner --json server-type list --arch x86          # data[0] = cheapest, with location
cli-anything-hetzner --json image list --arch x86                # pick ubuntu-*
cli-anything-hetzner --json server create web-1 --type <name> --image <image> --location <loc> --ssh-key <key> --dry-run
```

Monthly cleanup:

```bash
cli-anything-hetzner --json report cost
cli-anything-hetzner --json server delete <off server> --dry-run   # saves_monthly
```

## Budget

`~/.cli-anything-hetzner/config.json`, project currency, gross:

```json
{"max_server_monthly": "10.00", "monthly_budget": "50.00"}
```

Required before any create. `monthly_budget` caps current fleet + new server.
