# Stripe harness: SOP

## What it wraps

Stripe REST API (`https://api.stripe.com/v1`). No Stripe SDK. Network failures → `StripeError` with status 0. Plain `requests`, form-encoded bodies, JSON back. Stripe account = backend + state. No local project file.

Proposal + roadmap: [HKUDS/CLI-Anything#791](https://github.com/HKUDS/CLI-Anything/issues/791). This is phase 1.

## Why a guard layer

Other harnesses edit files. Undo exists. This one moves money. A wrong refund can't be undone from the CLI. So every write goes through `_write()` in `stripe_cli.py`:

1. `--dry-run` → print method, path, params, mode. Send nothing. Works without a key, except `refund create`: it reads the payment first (GET) to know currency and refundable amount, so it needs a key.
2. Live key without `--live` → refuse before any network call.
3. `refund create`, `subscription cancel` → need `--yes`. In live mode every write needs `--yes`.
4. One rule for every write, money or not (`decide()` in `core/attempts.py`): each write gets a new random key (POST sends it as `Idempotency-Key`, DELETE takes none) and is sent once. The CLI never retries or replays a write. An attempt is `pending` or `unknown` (open: Stripe may have done it), `ok`, or `failed` (4xx: nothing happened). While any attempt in the same mode (test/live) is open, every write in that mode is refused until you check Stripe and run `audit resolve --key K --outcome ok|failed`. Decide and send run under one file lock, so two writes at once can't both pass. `audit resolve` takes the same lock. `tests/test_attempts.py` checks the rule over every history of up to two earlier attempts.
5. Before any write (POST or DELETE), a `pending` row goes into `~/.cli-anything-stripe/audit.jsonl`. Log not writable → error, nothing sent. After the call, one more row: `ok`, `failed` (4xx) or `unknown` (network error, 5xx). Every row has an `audit_key` (the idempotency key for POST, a local id for DELETE). A row with no key is its own attempt, `row-N`, and `audit resolve --key row-N` settles it.

Refunds add a cap check (`core/guard.py: check_refund`):

- Config: `~/.cli-anything-stripe/config.json`, amounts in minor units.
  ```json
  {"max_refund": {"usd": 5000}, "daily_refund_cap": {"usd": 20000}}
  ```
- Live mode + no cap for that currency → refused.
- Daily total = refunds sent today (UTC, by first audit row), one per key:
  - `pending` / `unknown` → amount reserved. Stripe may have refunded.
  - later `failed` → reservation dropped.
  - later `ok` → counts max(Stripe's refund amount, reserved amount).
  - A crash between the `pending` row and the result leaves the attempt open: it reserves its amount and blocks all writes until resolved. Fails closed.

## Threat model

The guard protects one person or agent running the CLI against mistakes: a wrong amount, a live key by accident, a retry that refunds twice, a loop that refunds too much in a day. It assumes:

- One `CLI_ANYTHING_STRIPE_HOME` per Stripe account. Switching `STRIPE_API_KEY` to another account in the same mode while a write is open blocks that account too, until resolved.
- The audit log is only written by this CLI. Hand edits or a deleted log reset the caps.
- After a timeout a human checks the dashboard. The CLI doesn't look up the outcome itself.

Out of scope on purpose: automatic retries after an unknown outcome, caller-supplied idempotency keys, several machines sharing one cap.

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
    core/guard.py           key mode, refund caps, audit log, spend lock
    core/attempts.py        audit rows → attempts, the write rule, daily refund total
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
- `report mrr --by product`: same rules, split per (product, currency). `project` = product `metadata.project`, else null. Each row rounded on its own, so rows can sum 1 minor unit off `mrr`. Read by `cli-anything-devfinance report project`.
- `report churn --days N`: canceled with `canceled_at` in window / (current paying + canceled). Uses today's paying count, not count at window start. Approximation.

## Adding a command

1. Read-only → `_list()` or `client.request("GET", ...)` + `_out()`.
2. Write → build params, call `_write(st, "<object>.<verb>", method, path, params, dry_run=..., yes=...)`. Set `needs_yes=True` if it moves money or cuts off a customer.
3. Unit test with `FakeClient` in `test_core.py`. Add to test-mode flow in `test_full_e2e.py` if Stripe test mode supports it.
