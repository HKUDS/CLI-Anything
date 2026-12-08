# Medusa harness: SOP

## What it wraps

Medusa v2 Admin API, `{backend}/admin/...`. Secret API key as `Authorization: Basic <key>`. HTTPS, or http for localhost only. Plain `requests`.

Phase 4 (storefronts) of [HKUDS/CLI-Anything#791](https://github.com/HKUDS/CLI-Anything/issues/791).

| Command | Call | Guard |
|---|---|---|
| `status` | `GET /admin/stores` | read |
| `product list` | `GET /admin/products` + variants, `limit` / `offset` | read |
| `order list`, `order get` | `GET /admin/orders`, `GET /admin/orders/{id}` with payments | read |
| `order fulfill` | `POST /admin/orders/{id}/fulfillments` `{items, location_id}` | `--yes` |
| `refund create` | `POST /admin/payments/{payment}/refund` with `idempotency_key` | `--yes`, caps |

No checkout link: Medusa has no hosted checkout page. Buyers pay through your own storefront.

## Money rules (`core/storeguard.py`, same file in shopify, woocommerce)

- No test mode in Medusa. A backend `host[:port]` in `test_stores` (config) is test, any other is live. Live → every command needs `--live`. Use a local or staging backend with the test payment provider as your test store.
- `--dry-run` on every write: exact body, amount, currency, payment, `allowed` / `blocked_by`. Sends nothing.
- `--yes` for refund and fulfill.
- Caps: `max_refund`, `daily_refund_cap` per currency, decimal strings. Live refund without caps for its currency → refused.

```json
{"test_stores": ["localhost:9000"], "max_refund": {"USD": "50.00"}, "daily_refund_cap": {"USD": "200.00"}}
```

- Every write under a file lock: refused while any write in the same mode has no known outcome. Network error, 5xx, non-JSON → `unknown`, every write in that mode refused until `audit resolve`. 4xx with a JSON error → `failed`.
- Refunds send the attempt key as `idempotency_key`.

## Refunds (`core/refunds.py`)

Order fetched with `payment_collections.payments` plus their `captures` and `refunds`. Left on a payment = sum of capture amounts - sum of refund amounts, the same sum Medusa's refund workflow checks (a payment has no `captured_amount` field). First payment with enough left is used. More than any single payment has → refused. Payment in another currency, missing amounts → refused. Money only: no return, no restock.

Units: Medusa v2 stores prices in major units ($10.00 = `10`, [v1 to v2 guide](https://docs.medusajs.com/learn/introduction/from-v1-to-v2)). The refund route doesn't say; the harness assumes the same and sends `--amount` as a JSON number in major units. Check on a test backend first: dry run, refund `1`, then `order get` and look at the new refund's amount.

## Threat model

Protects one person or agent against: a live backend by accident, refunding more than intended or than was captured, a retry that refunds twice, a loop that refunds too much in a day, a key leak.

Assumes one `CLI_ANYTHING_MEDUSA_HOME` per backend and the audit log only written by this CLI. Out of scope: returns, claims, exchanges, order edits, shipments and labels, product writes, several machines sharing one cap. Medusa admin roles are the backstop.

## Errors

`{"error", "type", "code", "retryable"}`, exit 1. `GuardError` = safety rule. `retryable: true` only on reads.

A write that gets a redirect (3xx) is not followed: `requests` would resend a POST as a GET. Recorded as failed, code `redirect`. Set `MEDUSA_URL` to the address in the error.

## Layout

```
medusa/agent-harness/
  MEDUSA.md
  setup.py
  cli_anything/medusa/
    medusa_cli.py        commands, _write, REPL
    core/client.py       URL check, auth, paging, write outcomes
    core/refunds.py      which payment, what is left
    core/storeguard.py   mode, caps, attempts, audit, lock (same file in every storefront harness)
    utils/repl_skin.py   unmodified plugin copy
    skills/SKILL.md
    tests/
```
