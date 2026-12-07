---
name: "cli-anything-devfinance"
description: >-
  Solo-dev money view for agents. Pulls revenue and spend from the cli-anything Stripe, Hetzner and Porkbun harnesses, saves monthly snapshots, reports net, burn and runway, finds servers and domains worth cutting, pushes spend into Firefly III. Use when a task asks "am I profitable", "how much runway", "what am I paying for", or to log infra spend.
---

# cli-anything-devfinance

Adds up other cli-anything harnesses. JSON with `--json`. Holds no API keys.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=devfinance/agent-harness
cli-anything-devfinance --json sources     # shows which source CLIs are installed
```

Sources: `cli-anything-stripe`, `cli-anything-hetzner`, `cli-anything-porkbun` (PRs #792, #793, #794; README has branch installs until they merge). Each needs its own key env var.

## Rules for agents

- Run `pull` before any `report`. Reports read the latest snapshot.
- Every number is an estimate (`estimate: true`). Say so when you repeat it.
- `net_base: null` + `missing_fx: ["EUR"]` → ask the user for the rate and add it to `fx` in config. Never invent a rate.
- `report runway` needs `cash` in config. Ask the user. Don't guess a balance.
- `ledger sync` writes to the user's books. Run `--dry-run`, show the plan, get a yes, then `--yes`.
- Dry run `currency_ok: false` → pick `--currency` matching `account_currency`, or another account. `complete: false` → fix the failed source and `pull` again. Only use `--allow-partial` if the user says so.
- `report month` `complete: false` or burn/runway `incomplete_months` non-empty → say which source failed or came back partial (e.g. porkbun domain with no renewal price). Never treat the missing part as $0. Runway `status: incomplete` = no number, not "profitable".
- Numbers, not advice. Don't recommend cancelling things the user didn't ask about.

## Commands

```bash
cli-anything-devfinance --json pull [--source stripe]
cli-anything-devfinance --json report month [--month 2026-12]
cli-anything-devfinance --json report burn --months 3
cli-anything-devfinance --json report runway
cli-anything-devfinance --json find unused
cli-anything-devfinance --json ledger sync --firefly-account 3 [--currency EUR] --dry-run
cli-anything-devfinance --json ledger sync --firefly-account 3 --yes
cli-anything-devfinance --json audit list
```

## Output shapes

`pull`: `{"snapshot", "month", "lines", "by_source": {"stripe": 1}, "sources": {"porkbun": {"status": "partial", "error": "...", "lines": 3}}, "errors": {"porkbun": "partial: ..."}}`. Status per source: `ok`, `partial`, `failed`, `not_pulled`.

`report month`:

```json
{"month": "2026-12", "base_currency": "USD",
 "revenue": {"USD": "1500.00"}, "spend": {"EUR": "9.02", "USD": "1.00"},
 "net_base": "1489.08", "missing_fx": [], "estimate": true, "complete": true,
 "by_source": {"hetzner": {"revenue": {}, "spend": {"EUR": "9.02"}}}, "source_errors": {}}
```

`report runway`: `{"months": "20.0", "status": "burning", "cash_base", "avg_net_base", "missing_fx", "incomplete_months", "note"}`. `status: profitable` → `months: null`. `status: incomplete` → every month had a failed source.

`find unused`: `{"data": [{"source", "item", "reason", "monthly", "currency"}], "errors": {}}`.

`ledger sync --dry-run`: `{"create": [...], "update": [{"description", "id", "booked", "amount"}], "unchanged": N, "conflicts": [{"description", "ids", "now"}], "orphans": [{"description", "ids"}], "account_currency", "currency_ok", "complete", "source_errors"}`.

`ledger sync --yes`: same minus the lists, plus `{"created", "updated", "skipped_duplicate", "failed": [{"description", "error"}]}`. Exit 1 if `failed` non-empty. `conflicts` (booked twice) or `orphans` (booked, no longer in the snapshot) non-empty → tell the user. Devfinance never deletes.

## Errors

`{"error": "...", "type": "..."}`, exit 1. A source failing during `pull` lands in `errors` (and `sources.<name>.status`) and the rest still save. All sources failing → exit 1.

## Config

`~/.cli-anything-devfinance/config.json`:

```json
{"base_currency": "USD", "fx": {"EUR": "1.08"}, "cash": {"amount": "12000", "currency": "USD"},
 "sources": ["stripe", "hetzner", "porkbun"]}
```
