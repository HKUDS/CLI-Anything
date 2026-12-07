# Stripe harness: SOP

## What it wraps

Stripe REST API (`https://api.stripe.com/v1`). No Stripe SDK. Network failures → `StripeError` with status 0. Plain `requests`, form-encoded bodies, JSON back. Stripe account = backend + state. No local project file.

Proposal + roadmap: [HKUDS/CLI-Anything#791](https://github.com/HKUDS/CLI-Anything/issues/791). This is phase 1.

## Why a guard layer

Other harnesses edit files. Undo exists. This one moves money. A wrong refund can't be undone from the CLI. So every write goes through `_write()` in `stripe_cli.py`:

1. `--dry-run` → print method, path, params, mode. Send nothing. Works without a key, except `refund create`: it reads the payment first (GET) to know currency and refundable amount, so it needs a key.
2. Live key without `--live` → refuse before any network call.
3. `refund create`, `subscription cancel` → need `--yes`. In live mode every write needs `--yes`.
4. POST → `Idempotency-Key`, picked by `decide()` in `core/attempts.py`. It groups audit rows into attempts (one per key + request). An attempt is `pending` or `unknown` (open: Stripe may have done it), `ok`, or `failed` (4xx: nothing happened). One rule for every write, money or not: never send a POST that could repeat an open attempt, unless it replays that attempt's own key while Stripe still keeps it (23h, Stripe keeps keys at least 24h).
   - Scope: each attempt also records what it changes. A refund's scope is its charge (`charge:ch_…`), other writes use their request. An unresolved refund of a charge blocks any other refund of that charge, even with another `--amount` or `--reason`, until `audit resolve`. A row from before request ids (key `row-N`) doesn't name its object: an open one blocks every write to its endpoint until resolved. `audit resolve` writes the key it settles, so it closes `row-N` attempts too. It runs under the same lock as writes, so it can't race a retry in flight. Daily refund cap: an attempt counts on every day it could have refunded, from the day it started to the day it settled (open: every day until settled).
   - No open attempt → new random key. A new command after a success is a new write.
   - One open attempt under 23h → reuse its key. Stripe replays it, even after UTC midnight.
   - Open attempt over 23h, or two open attempts, or an open key also used for another request → refused until you check Stripe and run `audit resolve --key K --outcome ok|failed`.
   - `refund create --idempotency-key K`: sent as is, never swapped. Refused if K was used for a different request, if another key of the same refund is open, or if K was first used over 23h ago and didn't fail.
   - Decide and send run under one file lock for every write, so two runs of the same write can't both pick a new key.
   - `tests/test_attempts.py` runs every combination of earlier attempts (state, age, same request / same charge with other params / legacy row / other charge, key) × key choice (over 14000 cases) and checks these rules hold.
5. Before any write (POST or DELETE), a `pending` row goes into `~/.cli-anything-stripe/audit.jsonl`. Log not writable → error, nothing sent. After the call, one more row: `ok`, `failed` (4xx) or `unknown` (network error, 5xx). Every row has an `audit_key` (the idempotency key for POST, a local id for DELETE, which Stripe sends no key for). `audit resolve --key` takes either.

Refunds add a cap check (`core/guard.py: check_refund`):

- Config: `~/.cli-anything-stripe/config.json`, amounts in minor units.
  ```json
  {"max_refund": {"usd": 5000}, "daily_refund_cap": {"usd": 20000}}
  ```
- Live mode + no cap for that currency → refused.
- Daily total = today's audit rows, grouped by (idempotency key, request). A row for another request that reused the key settles nothing:
  - `pending` / `unknown` → amount reserved. Stripe may have refunded. A retry that replays that same key doesn't count it twice.
  - later `failed` → reservation dropped.
  - later `ok` → counts max(Stripe's refund amount, reserved amount), once per refund id.
  - A crash between the `pending` row and the result keeps the amount reserved for the rest of the day. Fails closed.

## Not in scope

- Card numbers, CVV, raw card data. No command takes them. Buyers pay on Stripe-hosted pages (payment links).
- Creating charges or PaymentIntents. Phase 1 sells through payment links only.
- Payouts, Connect, tax, disputes.
- Currency conversion. Reports group by currency.

## Layout

```
stripe/agent-harness/
  STRIPE.md                 this file
  setup.py
  cli_anything/stripe/
    stripe_cli.py           Click commands, _write guard flow, REPL
    core/client.py          HTTP, bracket encoding, paging, StripeError
    core/money.py           "9.99" <-> 999, zero/three-decimal currencies
    core/guard.py           key mode, refund caps, audit log, idempotency key
    core/reports.py         MRR, churn (pure functions)
    utils/repl_skin.py      unmodified plugin copy
    skills/SKILL.md
    tests/                  test_core.py, test_full_e2e.py, TEST.md
```

## Amounts

Input human amounts (`--amount 9.99`). `money.to_minor` converts per currency exponent:

- 0 decimals: BIF CLP DJF GNF JPY KMF KRW MGA PYG RWF VND VUV XAF XOF XPF
- 3 decimals: BHD JOD KWD OMR TND
- ISK, UGX: whole units only, but the API wants them x100 (5 UGX → `500`). Caps in config use that API number, so a 50,000 UGX cap = `5000000`.
- rest: 2

Too many decimals → error, never rounds. Source: https://docs.stripe.com/currencies

## Reports

- `report mrr`: active + past_due subs. Stripe's list without `status` already returns every non-canceled sub. Metered items and items with no per-unit price (tiered) are left out and counted in `skipped_items`. `unit_amount_decimal` used when `unit_amount` is null. Each recurring item normalized to month (year /12, week x52/12, day x365/12, then / interval_count). Trialing skipped. Discounts and tax ignored → list-price MRR.
- `report churn --days N`: canceled with `canceled_at` in window / (current paying + canceled). Uses today's paying count, not count at window start. Approximation.

## Adding a command

1. Read-only → `_list()` or `client.request("GET", ...)` + `_out()`.
2. Write → build params, call `_write(st, "<object>.<verb>", method, path, params, dry_run=..., yes=...)`. Set `needs_yes=True` if it moves money or cuts off a customer.
3. Unit test with `FakeClient` in `test_core.py`. Add to test-mode flow in `test_full_e2e.py` if Stripe test mode supports it.
