# Hetzner harness: SOP

## What it wraps

Hetzner Cloud API, `https://api.hetzner.cloud/v1`. Bearer token, JSON. Spec: https://docs.hetzner.cloud/cloud.spec.json. Plain `requests`, no SDK. Token env var `HCLOUD_TOKEN`, same as the official `hcloud` CLI.

Phase 2 (servers) of [HKUDS/CLI-Anything#791](https://github.com/HKUDS/CLI-Anything/issues/791). Siblings: Stripe (#792), Porkbun (#793).

## No sandbox → budget guard

Stripe and Porkbun have test modes. Hetzner doesn't. Every token can spend. So the guard is a budget, required before the first create:

```json
{"max_server_monthly": "10.00", "monthly_budget": "50.00"}
```

`~/.cli-anything-hetzner/config.json`, project currency, gross (with VAT).

`server create` flow:

1. Parse labels, `--max-monthly` (fail before network).
2. `GET /server_types?name=` → type. Unknown or deprecated → refuse.
3. Price at `--location` (`type_price`). Not sold there → error listing locations that are.
4. Take `write.lock` (held through step 9, so two creates at once can't both pass the budget). Fleet now = sum of monthly gross of every server (`fleet_cost`). Each server is priced from the `server_type` inside `GET /servers`. No price there for its location → the `/server_types` catalog (fetched once, only then). Neither → error. `/pricing` with no currency → error, never a blank.
5. `check_create`: budget missing → refuse. Type > `max_server_monthly` or `--max-monthly` → refuse. Fleet + new > `monthly_budget` → refuse.
6. `--dry-run` → price, fleet before/after, `allowed`, `blocked_by`. Exit 0 even when blocked, so an agent can still read the price.
7. No `--yes` → refuse with monthly price. No `--ssh-key` → write probe in `secrets/` first. Can't write → refuse before `POST`. Hetzner shows the root password once.
8. `pending` audit row, then `POST /servers`. 409 `uniqueness_error` → "earlier retry may have created it, check `server list`". Server names are unique per project, which stands in for idempotency keys (Hetzner has none).
9. Outcome row. `ok` needs a server id in the reply. `failed` = Hetzner error below 500, nothing created. `unknown` = network error, 5xx, 2xx without JSON or without a server id: it may exist, the error says to check `server list` (a retry with the same name can't create a second one).
10. Before the success audit row (Hetzner shows the password once, so nothing that can fail runs first): `root_password` (only when no `--ssh-key`) → `~/.cli-anything-hetzner/secrets/<name>.root_password`, 0600 (set on the open file before writing, symlinks refused), dir 0700. A reply with a password but no server id still saves the password. Windows: refused before the create, pass `--ssh-key` (chmod sets no per-user ACL there). Never stdout, never audit. No password in the reply, or save fails → error with the server id, and how to reset the password in the Hetzner Console or delete the server.

`server delete NAME` or `server delete --id N`. NAME is a name, or an id when no server has that name. Numeric NAME that is one server's name and another's id → refused, pass `--id`. Then `--dry-run` shows monthly saved → `--yes` → `DELETE`. The savings figure is best effort: `/pricing` failing blocks `--dry-run` but never a confirmed delete (`saves_monthly: null`, `pricing_error`). Hetzner delete protection (423 `protected`) passes through as an error. Delete logs `pending` then its outcome, same as create.

The client never reads an unreadable 2xx reply as `{}`: only 204 is an empty success.

## Money model

Each type has hourly + monthly price per location. Create quotes `hourly_gross` = server type + primary IPv4, with `server_hourly_gross` and `ipv4_hourly_gross` beside it. Hetzner bills the lower of the two, so monthly = upper bound. `report cost` sums upper bounds. Each row carries the server's `labels` as Hetzner sends them (`project` label read by `cli-anything-devfinance report project`).

A public IPv4 is a separate Primary IP with its own monthly price (`/pricing` → `primary_ips`, type `ipv4`, per location). `create` sends no `public_net`, so Hetzner makes a new IPv4 → its price is added to the new server's cost before the budget check. Fleet totals add the IPv4 price for every server with one attached. No IPv4 price for a location → error, not zero. Unattached primary IPs are not counted yet.

 Servers with status `off` are listed in `off_but_billed`: powering off doesn't stop billing, only delete does. Prices are strings like `"4.5100000000"` → `Decimal`, shown 2 dp (hourly 4 dp).

## Threat model

The guard protects one person or agent from mistakes: a server over budget, a forgotten billed server, a lost root password, a retry that creates twice (Hetzner refuses a second server with the same name). It assumes:

- One `CLI_ANYTHING_HETZNER_HOME` per Hetzner project.
- The audit log is a record, not a lock. No pending row can be written → nothing is sent. Once a request is sent, a failed audit write never hides the request's own result: the CLI reports what Hetzner did (or that the outcome is unknown, with the server id) and the pending row stays open.
- POSIX file permissions protect the root password file. On Windows, creates need `--ssh-key`.
- After an unknown outcome a human or agent checks `server list`. The CLI doesn't retry by itself.

Out of scope on purpose: several machines sharing one budget, a hand-edited audit log, Windows ACLs.

## Not in scope

Volumes, floating IPs, load balancers, networks, firewalls, snapshots, power actions, rebuild. Read prices for those via `/pricing` if a later phase needs them.

## Layout

```
hetzner/agent-harness/
  HETZNER.md
  setup.py
  cli_anything/hetzner/
    hetzner_cli.py       commands, create/delete flows, REPL
    core/client.py       HTTP, paging (next_page), errors
    core/pricing.py      type_price, fleet_cost, fmt
    core/guard.py        Budget, check_create, AuditLog, save_secret
    utils/repl_skin.py   unmodified plugin copy
    skills/SKILL.md
    tests/
```
