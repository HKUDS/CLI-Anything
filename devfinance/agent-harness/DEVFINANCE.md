# Devfinance harness: SOP

## What it wraps

No single API. It reads other cli-anything harnesses through their `--json` output and adds them up:

| Source | Command it runs | Gives |
|---|---|---|
| stripe (#792) | `cli-anything-stripe --json report mrr` | revenue: MRR per currency, minor units |
| hetzner (#794) | `cli-anything-hetzner --json report cost` | spend: monthly price per server, off-but-billed list |
| porkbun (#793) | `cli-anything-porkbun --json report renewals --days 3660` | spend: yearly renewal per domain. 3660 days covers 10-year registrations |
| firefly-iii | `cli-anything-firefly-iii --json transactions create ...` | write target for `ledger sync` |

Phase 3a of [HKUDS/CLI-Anything#791](https://github.com/HKUDS/CLI-Anything/issues/791). AWS, OpenAI, GitHub and Vercel billing come in 3b and 3c.

## Why subprocess, not import

Each harness is its own pip package. Importing one from another would tie versions together and break when one isn't installed. The JSON each prints is the contract. Missing CLI → that source fails with a `pip install` line, the other sources still run.

`run_cli` calls `[abs_path, "--json", *args]`, no shell, 120 s timeout. Non-zero exit → reads `error` from the JSON on stdout, else the last stderr line.

## Data model

Every source returns `Line(source, kind, month, item, amount, currency, estimate)`.

- `kind`: `revenue` or `spend`.
- `amount`: `Decimal`, major units. Output as strings with the currency's own decimals (USD 2, JPY 0, KWD 3). No floats anywhere.
- `estimate`: true for every 3a source. MRR is list price, Hetzner monthly price is an upper bound, domain cost is renewal / 12.

## History

Stripe, Hetzner and Porkbun only answer "what is it now". So `pull` saves a snapshot file per run:

```
~/.cli-anything-devfinance/snapshots/2026-12-03T10-00-00Z.json
{"taken_at", "month", "lines": [...],
 "sources": {"stripe": {"status": "ok", "error": null, "lines": 1},
             "porkbun": {"status": "partial", "error": "no renewal price for b.zz", "lines": 3}}}
```

`report burn --months N` takes the latest snapshot of each month and averages the last N months that have one. Run `pull` once a month (cron) and history builds up.

### Completeness (`core/coverage.py`)

Every enabled source gets a status in each snapshot: `ok`, `partial` (lines kept, the source said it left items out, e.g. a Porkbun TLD with no renewal price), `failed` (not installed, can't start, timed out, bad output), `not_pulled` (left out by `--source`). Repeated sources are fetched once.

`gaps(snapshot, enabled sources)` is the one rule for "complete". `report month`, `burn`, `runway` and `ledger sync` all call it. A gap is any status but `ok`, plus any source enabled now that the snapshot has no record of (enabled after it was taken). Missing data is never read as $0:

- `report month` → `complete: false`, `source_errors` names each gap.
- `burn` / `runway` → months with a gap are left out, listed in `incomplete_months`. All months incomplete → runway `status: incomplete`, no number.
- `ledger sync` → refused unless `--allow-partial`.

Older snapshot files (an `errors` dict, or a `sources` list) are read the same way.

### Errors

`collect()` is the one boundary between devfinance and a sibling CLI. `run_cli` turns every process failure into `SourceError` (not installed, can't start, timeout, non-zero exit, not JSON). Output with the wrong shape (missing key, wrong type, bad number) → that source `failed` with `unexpected output from <name>`. Adapters read top-level fields with `need(out, key, type)`, never `.get(key) or []`: a stale sibling that drops `mrr` or `servers` is a failed source, not zero revenue or zero spend. Any other exception is a devfinance bug and is not caught, so it can't hide as a source failure.

## Currencies

Never converted without a rate you set. Config:

```json
{
  "base_currency": "USD",
  "fx": {"EUR": "1.08"},
  "cash": {"amount": "12000", "currency": "USD"},
  "sources": ["stripe", "hetzner", "porkbun"]
}
```

`fx[EUR] = 1.08` means 1 EUR = 1.08 USD. Rates must be > 0, else config load fails. Totals per currency are always shown. A base-currency subtotal is `null` only when its own side has a currency with no rate. `net_base` and runway need both sides. `missing_fx` names the currency. No guessed rate, no FX API call.

## Runway

`runway months = cash_base / -avg_net`, 1 dp, from the unrounded average (`avg_net_exact`), so a burn under a cent still reads as burning. Net ≥ 0 → `status: profitable`, `months: null`. Output carries a note: estimate from list prices, not financial advice.

## find unused

Live calls, not snapshot:

- Hetzner: servers powered off but still billed.
- Porkbun: domains with auto-renew on that renew within 60 days. Not proof they're unused, just the last cheap moment to decide.

## ledger sync

Writes one Firefly III withdrawal per spend line of a month:

| Firefly field | Value |
|---|---|
| description | `<source> <item> <month>`, e.g. `hetzner server:4711 2026-12`. Hetzner items use the server id, so a rename doesn't book a second withdrawal |
| amount | line amount, currency's own decimals |
| date | `<month>-01` |
| source account | `--firefly-account` |
| category | `devfinance:<source>` |
| tags | `cli-anything-devfinance,<source>` |
| notes | `estimate` when the line is one |

Only lines in one currency per run (`--currency`, default base), because a Firefly account has one currency. The Firefly CLI can't set a currency per transaction, so devfinance reads the account's currency first (`accounts get --id`). Account currency ≠ line currency → refused, otherwise 4.51 EUR would be booked as 4.51 USD.

Plan (`core/ledger.py`). First `transactions list` for that account and month (every page). Each line's description maps to at most one booked withdrawal:

| Booked in Firefly | Action |
|---|---|
| no | create |
| once, same amount | unchanged |
| once, other amount (estimate moved) | update that transaction's amount |
| more than once | conflict: left alone, listed |
| tagged `cli-anything-devfinance` but no longer in the snapshot | orphan: listed, never deleted |

Firefly is the record of what's booked, not a local log, so re-runs are safe from any machine. Can't read the list, or a row is missing a field → error before any write.

Guards, same as the other money harnesses: `--dry-run` shows the plan (create, update, conflicts, orphans), account currency and any gaps, and writes nothing. Without `--yes` → refused. Snapshot with a gap → refused unless `--allow-partial`. Every create or update → `audit.jsonl` row (`ok`, `duplicate`, `failed`). A Firefly duplicate-hash rejection on create counts as `skipped_duplicate`. Any other failure → listed in `failed`, exit 1.

## Files

```
~/.cli-anything-devfinance/        (CLI_ANYTHING_DEVFINANCE_HOME overrides)
  config.json
  snapshots/*.json
  audit.jsonl
```

No keys stored here. Each sibling reads its own key from its own env var.

## Limits

- 3a numbers are estimates. Real billed amounts arrive with 3b/3c sources.
- Burn needs snapshots from past months. First run = one month of data.
- Not tax, accounting or investment advice.
