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
{"taken_at", "month", "lines": [...], "errors": {"porkbun": "..."}, "sources": ["hetzner", "porkbun", "stripe"]}
```

`report burn --months N` takes the latest snapshot of each month and averages the last N months that have one. Run `pull` once a month (cron) and history builds up.

`pull --source S` records every other enabled source in `errors` as `not pulled`, so a filtered snapshot is never read as complete. Repeated sources are fetched once.

`sources` is what the pull was meant to cover. Enable a source later and older months don't have it: `report month`, `burn`, `runway` and `ledger sync` treat that source as missing for those months ("not in this snapshot"), not as $0. Snapshots from before this field use the sources seen in their lines and errors.

A month whose snapshot has a failed source is left out of the average and listed in `incomplete_months`. A missing spend source would read as zero spend and make runway look longer than it is. All months incomplete → `runway` says `status: incomplete`, no number. Don't use a source? Drop it from `sources` in config so it stops failing.

A source can also come back partial. Porkbun has no renewal price for some TLDs. Those domains are not counted as $0: `pull` keeps the priced lines, puts the unpriced domains in `errors.porkbun`, and the month counts as incomplete like a failed source.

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

`fx[EUR] = 1.08` means 1 EUR = 1.08 USD. Totals per currency are always shown. Base-currency totals (`net_base`, runway) are `null` when a rate is missing, and `missing_fx` names the currency. No guessed rate, no FX API call.

## Runway

`runway months = cash_base / -avg_net_base`, 1 dp. Net ≥ 0 → `status: profitable`, `months: null`. Output carries a note: estimate from list prices, not financial advice.

## find unused

Live calls, not snapshot:

- Hetzner: servers powered off but still billed.
- Porkbun: domains with auto-renew on that renew within 60 days. Not proof they're unused, just the last cheap moment to decide.

## ledger sync

Writes one Firefly III withdrawal per spend line of a month:

| Firefly field | Value |
|---|---|
| description | `<source> <item> <month>`, e.g. `hetzner server:web 2026-12` |
| amount | line amount, currency's own decimals |
| date | `<month>-01` |
| source account | `--firefly-account` |
| category | `devfinance:<source>` |
| tags | `cli-anything-devfinance,<source>` |
| notes | `estimate` when the line is one |

Only lines in one currency per run (`--currency`, default base), because a Firefly account has one currency. The Firefly CLI can't set a currency per transaction, so devfinance reads the account's currency first (`accounts get --id`). Account currency ≠ line currency → refused, otherwise 4.51 EUR would be booked as 4.51 USD.

Guards, same as the other money harnesses: `--dry-run` shows the plan, account currency and any failed sources, and writes nothing. Without `--yes` → refused. Snapshot with a failed source → refused unless `--allow-partial`, because that source's spend would be silently missing from the books. Every create attempt → `audit.jsonl` row (`created`, `duplicate`, `failed`).

Re-runs: the Firefly harness sends `error_if_duplicate_hash: true`, so Firefly rejects an identical transaction. Devfinance counts that as `skipped_duplicate`, not a failure. Any other failure → listed in `failed`, exit 1.

Changed estimates: a line booked before (per the local audit log) whose amount moved since, e.g. a price change between pulls, is not sent. Firefly would take it as a new withdrawal and the month would hold both. It is listed in `changed_since_booked` with the booked and new amount. Edit that transaction in Firefly by hand.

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
