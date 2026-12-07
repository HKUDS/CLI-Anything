# Porkbun harness: SOP

## What it wraps

Porkbun API v3, `https://api.porkbun.com/api/json/v3`. POST + JSON body, keys in body. Spec: https://porkbun.com/api/json/v3/spec (v3.118 when written). Plain `requests`, no SDK.

Phase 2 (domains) of [HKUDS/CLI-Anything#791](https://github.com/HKUDS/CLI-Anything/issues/791).

## Why Porkbun

- Public pricing endpoint, no key.
- Register and renew by API, paid from account credit. CLI never sees a card.
- Real sandbox: `pk1_sb_` keys, same URL, fake credit, `sandbox: true` in replies.
- Server-side `dryRun` on billable calls returns exact cost, balance, `wouldSucceed`.
- Server-side monthly API spend limit ($100 default) on top of this CLI's caps.

## Attempts (`core/attempts.py`)

Audit rows are grouped into attempts, one per idempotency key. An attempt is `pending` or `unknown` (open: Porkbun may have done it), `ok`, or `failed`. One rule for every write (register, renew, auto-renew), in `decide()`: each write gets a new random key and is sent once. The CLI never retries or replays a write. While any attempt in the same mode (sandbox/live) is open, every write in that mode is refused until you check the account and run `audit resolve --key K --outcome ok|failed`.

- A row with no key is its own attempt, `row-N`. `audit resolve --key row-N` settles it.
- Every write goes through `_send`: `pending` row, call, outcome row. Decide and send run under one file lock, and `audit resolve` takes the same lock, so two writes at once can't both pass.
- Daily cap: purchases sent today (UTC, by first audit row). Open ones reserve their cost, `failed` counts 0, `ok` counts max(sent cost, reply cost).
- `tests/test_attempts.py` checks the rule over every history of up to two earlier attempts.

## Threat model

The guard protects one person or agent running the CLI against mistakes: a live key by accident, a quote that jumped, a retry that buys twice, a loop that spends too much in a day. It assumes:

- One `CLI_ANYTHING_PORKBUN_HOME` per Porkbun account. Switching keys to another account in the same mode while a write is open blocks that account too, until resolved.
- The audit log is only written by this CLI. Hand edits or a deleted log reset the caps.
- After a timeout a human checks the account. The CLI doesn't look up the outcome itself.

Out of scope on purpose: automatic retries after an unknown outcome, caller-supplied idempotency keys, several machines sharing one cap. Porkbun's own monthly API spend limit is the backstop for those.

## Purchase flow (`_purchase` in `porkbun_cli.py`)

0. Under the lock: `decide()`. Any open attempt in this mode → refused, nothing sent (not even a quote).
1. `checkDomain` → available? premium? price, `minDuration`, renewal price.
2. Guess cost: register = price × minDuration, renew = renewal price.
3. Same call with `dryRun: true`. If server cost ≠ guess, quote again with server cost. `wouldSucceed` false → stop with server `message`.
4. `--max-price` check against quote.
5. `check_spend`: `max_order_cents`, `daily_spend_cap_cents` from `~/.cli-anything-porkbun/config.json`. Live + cap missing → refuse. Today's spend: see Attempts.
6. `--dry-run` → print quote with `allowed` + `blocked_by`, stop. Exit 0 even when caps block it, so you can see the price before setting caps.
7. No `--yes` → refuse, show cost.
8. `pending` audit row, then real call with quoted cost + a new random `Idempotency-Key`. Renewing twice on purpose renews twice. Log not writable → error, nothing bought.
9. Audit line with the idempotency key. Error outcome: `failed` (Porkbun answered a structured JSON error below 500, nothing charged) or `unknown` (network error, 5xx, non-JSON reply even with HTTP 200, `IDEMPOTENCY_KEY_IN_USE`: maybe charged). `unknown` reserves its cost and blocks every write in its mode until `audit resolve`. A crash between `pending` and the result leaves the attempt open the same way. Fails closed.

Porkbun rejects a `cost` that doesn't match its price (`COST_MISMATCH`), so a stale price can't overcharge. Step 3 avoids that error in the normal case.

## Errors

`{"status": "ERROR", "code", "message", "next_action": {"hint", "retryable"}}`. checkDomain rate limits can come back as HTTP 200, so the client checks `status`, not the HTTP code. CLI JSON errors include `code` and `retryable`.

Rate limits: checkDomain 10 per 10 s. Register attempts 1 per s.

## Not in scope

- Transfers, DNS, SSL, email, hosting.
- `payWith: card|usdc`. Credit balance only.
- Premium names (API can't buy them).

## Layout

```
porkbun/agent-harness/
  PORKBUN.md
  setup.py
  cli_anything/porkbun/
    porkbun_cli.py       commands, _purchase, REPL
    core/client.py       HTTP, ERROR mapping, network errors
    core/money.py        "9.73" <-> 973 cents
    core/guard.py        sandbox/live, spend caps, audit, spend lock
    core/attempts.py     audit rows → attempts, the write rule, daily spend
    core/reports.py      renewal forecast
    utils/repl_skin.py   unmodified plugin copy
    skills/SKILL.md
    tests/
```

## Renewal forecast

`report renewals --days N`: `listAll` with `expiringWithinDays`, priced with public `/pricing/get` renewal per TLD. List price. Exact per-domain quote = `domain renew NAME --dry-run`. TLDs missing from pricing → `unknown_tld`.
