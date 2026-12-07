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

Audit rows are grouped into attempts (one per idempotency key + request). An attempt is `pending` or `unknown` (open: Porkbun may have done it), `ok`, or `failed`. `decide()` picks the key for every write (register, renew, auto-renew). Each attempt has a scope: action + domain (`domain.renew:x.com`). One rule: never send a call while any attempt in the same scope is open, unless it replays that attempt's own key while Porkbun still keeps it (23h of its 24h).

- No open attempt → new random key. Renewing twice on purpose renews twice.
- One open attempt under 23h → replay it: original cost, original key, no quote, no availability check (the first try may have registered the name). Porkbun replays a stored response only for an identical body.
- Open attempt for the same domain with other params (another `--years`, or a row from before request ids, key `row-N`), open attempt over 23h, two open attempts, or an open key also used for another request → refused until you check the account and run `audit resolve --key K --outcome ok|failed`.
- `audit resolve` writes a row with the key it settles, so it closes legacy `row-N` attempts too. It runs under the same lock as purchases, so it can't race a retry in flight.
- Daily cap: an attempt counts on every day it could have charged, from the day it started to the day it settled (open: every day until settled). A purchase sent before midnight and accepted on a replay after it counts on both days.
- Every write goes through `_send`: `pending` row, call, outcome row. Decide and send run under one file lock, so two runs of the same purchase can't both pick a new key.
- `tests/test_attempts.py` runs every combination of earlier attempts (state, age, same request / same domain with other params / legacy row / other domain, key; over 8500 cases) against these rules.

## Purchase flow (`_purchase` in `porkbun_cli.py`)

0. Under the lock: `decide()`. Replay → skip to step 4 with the attempt's cost. Refused → stop.
1. `checkDomain` → available? premium? price, `minDuration`, renewal price.
2. Guess cost: register = price × minDuration, renew = renewal price.
3. Same call with `dryRun: true`. If server cost ≠ guess, quote again with server cost. `wouldSucceed` false → stop with server `message`.
4. `--max-price` check against quote.
5. `check_spend`: `max_order_cents`, `daily_spend_cap_cents` from `~/.cli-anything-porkbun/config.json`. Live + cap missing → refuse. Today's spend = attempts started today: open ones reserve their cost, `failed` counts 0, `ok` counts its cost (max seen) once per order id. A replayed attempt isn't counted twice.
6. `--dry-run` → print quote with `allowed` + `blocked_by`, stop. Exit 0 even when caps block it, so you can see the price before setting caps.
7. No `--yes` → refuse, show cost.
8. `pending` audit row, then real call with quoted cost + `Idempotency-Key`. New purchase → new random key, so renewing twice on purpose renews twice. Step 0 replay → the open attempt's key and body, so a retry (even after UTC midnight) can't buy twice. Log not writable → error, nothing bought.
9. Audit line with the idempotency key. Error outcome: `failed` (Porkbun answered a structured JSON error below 500, nothing charged) or `unknown` (network error, 5xx, non-JSON reply even with HTTP 200, `IDEMPOTENCY_KEY_IN_USE`: maybe charged). `unknown` keeps counting toward the daily cap until a retry with the same key succeeds or fails for sure. A crash between `pending` and the result keeps the cost reserved for the rest of the day. Fails closed.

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
    core/guard.py        sandbox/live, spend caps, audit, idempotency
    core/reports.py      renewal forecast
    utils/repl_skin.py   unmodified plugin copy
    skills/SKILL.md
    tests/
```

## Renewal forecast

`report renewals --days N`: `listAll` with `expiringWithinDays`, priced with public `/pricing/get` renewal per TLD. List price. Exact per-domain quote = `domain renew NAME --dry-run`. TLDs missing from pricing → `unknown_tld`.
