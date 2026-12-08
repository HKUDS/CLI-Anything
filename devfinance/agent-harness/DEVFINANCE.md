# Devfinance harness: SOP

## What it wraps

No single API. It reads other cli-anything harnesses through their `--json` output and adds them up:

| Source | Command it runs | Gives |
|---|---|---|
| stripe (#792) | `cli-anything-stripe --json report mrr --by product` | revenue: MRR per product and currency, minor units, product `metadata.project` |
| hetzner (#794) | `cli-anything-hetzner --json report cost` | spend: monthly price per server, `project` label, off-but-billed list |
| porkbun (#793) | `cli-anything-porkbun --json report renewals --days 3660` | spend: yearly renewal per domain. 3660 days covers 10-year registrations |
| aws | `cli-anything-aws-cost --json spend month --month M` | spend: billed, per service and project tag. $0.01 per uncached request, the harness caches and caps |
| openai | `cli-anything-openai-billing --json spend month --month M` | spend: billed, per line item and project |
| github | `cli-anything-github-billing --json spend month --month M --org O` | spend: billed net usage, per SKU and repo |
| vercel | `cli-anything-vercel --json spend month --month M` | spend: billed, per SKU and project (LA-time month) |
| firefly-iii | `cli-anything-firefly-iii --json transactions create ...` | write target for `ledger sync` |

Phases 3a-3d of [HKUDS/CLI-Anything#791](https://github.com/HKUDS/CLI-Anything/issues/791). The four spend sources are opt-in: add them to `sources` in config. Default stays stripe, hetzner, porkbun, so a pull never fails on a harness you never installed.

The four spend harnesses print one shared shape, read by `sources/_spend.py`:

```json
{"month": "2026-11", "currency": "USD", "complete": true, "estimate": false, "total": "41.20",
 "lines": [{"item": "service:EC2", "amount": "30.10", "project": "myapp"}]}
```

Wrong month, `total` ≠ sum of lines, missing `project` field, non-string amount → that source failed. `estimate = not complete`.

`complete: false` (month not final) → source status `partial`, lines kept. So the month is incomplete and burn leaves it out: a half-month of spend would read as a whole one. After the vendor settles (~3 days after month end):

```bash
cli-anything-devfinance --json pull --month 2026-11
```

Re-fetches only the enabled billed sources (aws, openai, github, vercel) for that past month and saves a new snapshot for it. Stripe, Hetzner, Porkbun lines are kept from the month's own latest snapshot: they only report now. No snapshot for that month → refused.

## Why subprocess, not import

Each harness is its own pip package. Importing one from another would tie versions together and break when one isn't installed. The JSON each prints is the contract. Missing CLI → that source fails with a `pip install` line, the other sources still run.

`run_cli` calls `[abs_path, "--json", *args]`, no shell, 120 s timeout. Non-zero exit → reads `error` from the JSON on stdout, else the last stderr line.

## Data model

Every source returns `Line(source, kind, month, item, amount, currency, estimate, project)`.

- `kind`: `revenue` or `spend`.
- `amount`: `Decimal`, major units. Output as strings with the currency's own decimals (USD 2, JPY 0, KWD 3). No floats anywhere.
- `estimate`: always true for stripe, hetzner, porkbun (MRR is list price, Hetzner monthly price is an upper bound, domain cost is renewal / 12). For the billed spend sources: true until the vendor's month is closed and final.
- `project`: the vendor's own project value, raw (AWS tag, Vercel project, OpenAI `project_id`, GitHub repo, Stripe `metadata.project`, Hetzner label `project`). Null when the vendor has none. Old snapshots without it load as null.
- `item` is unique per source in a snapshot, because the ledger keys on it. Spend-source lines with a project get `<item> @<project>` (`service:EC2 @myapp`).

## History

Stripe, Hetzner and Porkbun only answer "what is it now". So `pull` saves a snapshot file per run:

```
~/.cli-anything-devfinance/snapshots/2026-12-03T10-00-00Z.json
{"taken_at", "month", "lines": [...],
 "sources": {"stripe": {"status": "ok", "error": null, "lines": 1},
             "porkbun": {"status": "partial", "error": "no renewal price for b.zz", "lines": 3}}}
```

`report burn --months N` takes the latest snapshot of each month and averages the last N months that have one. Run `pull` once a month (cron) and history builds up. With billed sources, also run `pull --month <last month>` after the 3rd. Burn and runway carry `estimate: true` when any line in the months used is an estimate.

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
  "sources": ["stripe", "hetzner", "porkbun", "aws", "github"],
  "github": {"org": "my-org"},
  "stripe_live": true,
  "projects": {"myapp": {"stripe": ["product:prod_123"]}}
}
```

`github` (`{"org": ...}` or `{"user": ...}`) is needed by the github source.

`stripe_live`: set `true` when `STRIPE_API_KEY` is a live key. cli-anything-stripe refuses a live key without `--live`, reads included, so without it the stripe source fails. devfinance then sends `--live` on its one Stripe call, `report mrr --by product`, which only reads. Default `false`.

`fx[EUR] = 1.08` means 1 EUR = 1.08 USD. Rates must be > 0, else config load fails. Totals per currency are always shown. A base-currency subtotal is `null` only when its own side has a currency with no rate. `net_base` and runway need both sides. `missing_fx` names the currency. No guessed rate, no FX API call.

## Projects (`report project`)

Every line lands in exactly one project, so projects sum to `report month`. Order (`core/projects.py`), first hit wins:

1. Config map. An id equal to the line's `item` or vendor `project`, under the line's source.
2. Vendor `project` value.
3. `unassigned` (always in the output, zero when empty).

```json
"projects": {"myapp": {"stripe": ["product:prod_123"], "porkbun": ["domain:myapp.com"], "aws": ["legacy-tag"]}}
```

Ids are line items as stored (`product:prod_123`, `domain:a.com`, `server:42`) or vendor project values. One id under two projects for the same source → config load error. Porkbun domains have no tags: map them here. Applied at report time, so a map change re-labels old snapshots.

```json
{"month": "2026-11", "base_currency": "USD",
 "projects": {"myapp": {"revenue_base": "1240.00", "spend_base": "310.00", "net_base": "930.00", "lines": 4},
              "unassigned": {"revenue_base": "0.00", "spend_base": "100.00", "net_base": "-100.00", "lines": 2}},
 "missing_fx": [], "estimate": true, "complete": true, "source_errors": {}}
```

Same FX rule as `report month`: each side needs only its own rates, net needs both.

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
| description | `<source> <item> <month>`, e.g. `hetzner server:4711 2026-12`, `aws service:EC2 @myapp 2026-12`. Hetzner items use the server id, so a rename doesn't book a second withdrawal. A changed vendor tag is a new item: old one shows as orphan |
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

- Stripe, Hetzner, Porkbun numbers are estimates. AWS, OpenAI, GitHub, Vercel are billed amounts, final a few days after month end.
- `pull` asks each spend source for the current UTC month. Vercel months are LA time: for the first 7-8 hours of a UTC month the Vercel month hasn't started, so the source fails until then.
- MRR per product is rounded per row: can differ from `report mrr` by a minor unit per product.
- Burn needs snapshots from past months. First run = one month of data.
- Not tax, accounting or investment advice.
