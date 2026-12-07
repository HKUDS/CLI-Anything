# TEST.md: cli-anything-porkbun

## Part 1: plan

| File | Count | Needs |
|---|---|---|
| `test_core.py` | 62 | nothing. Fake HTTP session, fake client, Click `CliRunner` |
| `test_attempts.py` | 16 | nothing. Pure functions. One test runs every combination of earlier attempts (over 8500 cases) |
| `test_full_e2e.py` `TestCLISubprocess` | 4 | installed `cli-anything-porkbun` |
| `test_full_e2e.py` `TestPublicPricing` | 1 | network. Real public `/pricing/get`, no keys |
| `test_full_e2e.py` `TestSandbox` | 1 | `PORKBUN_API_KEY=pk1_sb_...` sandbox key. Skipped without it. Live keys never used |

### Unit coverage

- `core/attempts.py`: cap counts an attempt on every day from start to settlement (open: until settled), rows grouped into attempts (keyless legacy row kept), `decide()` safety rules over every combination of state × age × request (same / same domain other params / legacy / other domain) × key: no send while another attempt for the same domain is open, no send past a stale open attempt, no second key while one is open, no key reused across requests, no expired key resent, a replay carries the original attempt and cost. Liveness: new key when nothing logged, replay of a fresh open attempt, new order after a success. Spend sum: open reserved, failed dropped, reserved max kept, order id once, replayed key and non-spend actions excluded. Checked by breaking 3 rules on purpose: each one fails the test.
- `money`: dollars to cents, rejects 3 decimals, zero, negative, junk, empty.
- `client`: keys in body, `Idempotency-Key` header, no auth for pricing, auth without keys, `status: ERROR` on HTTP 200, HTTP 400 code, non-JSON body, network error → `NETWORK` retryable, env key loading.
- `guard`: sandbox vs live prefix, `--live` mismatch both ways, config load, live needs both caps, per-order and daily caps, audit spend sum (ok + same mode + register/renew only), idempotency key ignores secrets.
- `reports`: forecast window, sort by expiry, unknown TLD, auto-renew subtotal.
- `porkbun_cli`: `audit resolve` under the spend lock, legacy open row (no request_id) blocks the same domain until `audit resolve --key row-N`, missing keys JSON, live block before network, status, pricing body + no auth + works without keys, check parsing, register dry run uses server quote and stops, unavailable, premium, quote says would fail, needs `--yes` with cost in message, `--max-price`, success + audit, failure audited, daily cap from audit, live without caps, renew uses renewal price, requote when server cost differs, auto-renew + dry run, auto-renew timeout logged pending + unknown and retry replays key, decide + quote + cap + buy + log under one lock, list paging at 1000, renewals report, audit list.

### E2E scenarios

- **Subprocess, offline.** Help lists groups. Missing keys JSON error. Live key refused before network. Auto-renew dry run without keys.
- **Public pricing, real API.** `price list --tld com,dev`. Both TLDs back, registration + renewal parse to cents in 1-200 USD. Prints prices.
- **Sandbox buy flow, real API.** Simulates a solo dev buying a project domain. status → check random `.com` → register `--dry-run` (would succeed, cost ≥ check price) → register without `--yes` refused → register `--yes` (order id, cost = quote) → list contains it → auto-renew off → renewals forecast contains it → audit = register, auto_renew (each with a pending row first).

## Part 2: results

macOS, Python 3.14, installed command (`CLI_ANYTHING_FORCE_INSTALLED=1`), network on, no sandbox key.

```
cli_anything/porkbun/tests/test_attempts.py::test_decide_never_double_buys PASSED
cli_anything/porkbun/tests/test_attempts.py::test_liveness PASSED
cli_anything/porkbun/tests/test_attempts.py::test_spend_total[specs0-100] PASSED
cli_anything/porkbun/tests/test_attempts.py::test_spend_total[specs1-100] PASSED
cli_anything/porkbun/tests/test_attempts.py::test_spend_total[specs2-0] PASSED
cli_anything/porkbun/tests/test_attempts.py::test_spend_total[specs3-700] PASSED
cli_anything/porkbun/tests/test_attempts.py::test_spend_total[specs4-300] PASSED
cli_anything/porkbun/tests/test_attempts.py::test_spend_total[specs5-300] PASSED
cli_anything/porkbun/tests/test_attempts.py::test_spend_total_counts_every_day_an_attempt_could_charge[rows0-2026-12-07-500] PASSED
cli_anything/porkbun/tests/test_attempts.py::test_spend_total_counts_every_day_an_attempt_could_charge[rows1-2026-12-06-500] PASSED
cli_anything/porkbun/tests/test_attempts.py::test_spend_total_counts_every_day_an_attempt_could_charge[rows2-2026-12-07-500] PASSED
cli_anything/porkbun/tests/test_attempts.py::test_spend_total_counts_every_day_an_attempt_could_charge[rows3-2026-12-08-500] PASSED
cli_anything/porkbun/tests/test_attempts.py::test_spend_total_counts_every_day_an_attempt_could_charge[rows4-2026-12-07-0] PASSED
cli_anything/porkbun/tests/test_attempts.py::test_spend_total_counts_every_day_an_attempt_could_charge[rows5-2026-12-07-0] PASSED
cli_anything/porkbun/tests/test_attempts.py::test_spend_total_counts_every_day_an_attempt_could_charge[rows6-2026-12-07-0] PASSED
cli_anything/porkbun/tests/test_attempts.py::test_spend_total_excludes_replayed_key_and_other_actions PASSED
cli_anything/porkbun/tests/test_core.py::test_to_cents PASSED
cli_anything/porkbun/tests/test_core.py::test_fmt_cents PASSED
cli_anything/porkbun/tests/test_core.py::test_call_adds_keys_and_idem PASSED
cli_anything/porkbun/tests/test_core.py::test_call_no_auth_for_pricing PASSED
cli_anything/porkbun/tests/test_core.py::test_call_auth_without_keys_raises PASSED
cli_anything/porkbun/tests/test_core.py::test_error_on_http_200_status_error PASSED
cli_anything/porkbun/tests/test_core.py::test_error_on_http_400 PASSED
cli_anything/porkbun/tests/test_core.py::test_error_non_json PASSED
cli_anything/porkbun/tests/test_core.py::test_network_error PASSED
cli_anything/porkbun/tests/test_core.py::test_get_keys PASSED
cli_anything/porkbun/tests/test_core.py::test_key_mode PASSED
cli_anything/porkbun/tests/test_core.py::test_check_mode PASSED
cli_anything/porkbun/tests/test_core.py::test_guard_config_load PASSED
cli_anything/porkbun/tests/test_core.py::test_check_spend_live_needs_caps PASSED
cli_anything/porkbun/tests/test_core.py::test_check_spend_caps PASSED
cli_anything/porkbun/tests/test_core.py::test_audit_spent_today PASSED
cli_anything/porkbun/tests/test_core.py::test_new_key_random PASSED
cli_anything/porkbun/tests/test_core.py::test_renewal_forecast PASSED
cli_anything/porkbun/tests/test_core.py::test_missing_keys_json_error PASSED
cli_anything/porkbun/tests/test_core.py::test_live_key_blocked PASSED
cli_anything/porkbun/tests/test_core.py::test_status PASSED
cli_anything/porkbun/tests/test_core.py::test_price_list_no_auth PASSED
cli_anything/porkbun/tests/test_core.py::test_price_list_works_without_keys PASSED
cli_anything/porkbun/tests/test_core.py::test_domain_check PASSED
cli_anything/porkbun/tests/test_core.py::test_register_dry_run_uses_server_quote PASSED
cli_anything/porkbun/tests/test_core.py::test_register_unavailable PASSED
cli_anything/porkbun/tests/test_core.py::test_register_premium_refused PASSED
cli_anything/porkbun/tests/test_core.py::test_register_quote_would_fail PASSED
cli_anything/porkbun/tests/test_core.py::test_register_needs_yes PASSED
cli_anything/porkbun/tests/test_core.py::test_register_max_price PASSED
cli_anything/porkbun/tests/test_core.py::test_register_success_audits PASSED
cli_anything/porkbun/tests/test_core.py::test_register_failure_audited PASSED
cli_anything/porkbun/tests/test_core.py::test_register_daily_cap PASSED
cli_anything/porkbun/tests/test_core.py::test_live_register_without_caps PASSED
cli_anything/porkbun/tests/test_core.py::test_renew_uses_renewal_price PASSED
cli_anything/porkbun/tests/test_core.py::test_auto_renew PASSED
cli_anything/porkbun/tests/test_core.py::test_auto_renew_logs_pending_and_retry_replays_key PASSED
cli_anything/porkbun/tests/test_core.py::test_legacy_open_row_blocks_until_resolved PASSED
cli_anything/porkbun/tests/test_core.py::test_audit_resolve_runs_under_spend_lock PASSED
cli_anything/porkbun/tests/test_core.py::test_auto_renew_dry_run PASSED
cli_anything/porkbun/tests/test_core.py::test_domain_list_pages PASSED
cli_anything/porkbun/tests/test_core.py::test_report_renewals PASSED
cli_anything/porkbun/tests/test_core.py::test_audit_list PASSED
cli_anything/porkbun/tests/test_core.py::test_register_requotes_when_server_cost_differs PASSED
cli_anything/porkbun/tests/test_core.py::test_spend_lock_is_exclusive PASSED
cli_anything/porkbun/tests/test_core.py::test_purchase_cap_check_buy_and_audit_inside_lock PASSED
cli_anything/porkbun/tests/test_core.py::test_whois_privacy_sent_as_boolean PASSED
cli_anything/porkbun/tests/test_core.py::test_live_dry_run_without_caps_still_quotes PASSED
cli_anything/porkbun/tests/test_core.py::test_live_buy_without_caps_refused PASSED
cli_anything/porkbun/tests/test_core.py::test_network_error_purchase_counts_as_unknown PASSED
cli_anything/porkbun/tests/test_core.py::test_4xx_purchase_counts_as_failed PASSED
cli_anything/porkbun/tests/test_core.py::test_spent_today_settles_unknown_and_dedups_orders PASSED
cli_anything/porkbun/tests/test_core.py::test_purchase_not_sent_when_audit_unwritable PASSED
cli_anything/porkbun/tests/test_core.py::test_spent_today_pending_and_unknown_same_key_count_once PASSED
cli_anything/porkbun/tests/test_core.py::test_retry_after_midnight_replays_original_body_and_key PASSED
cli_anything/porkbun/tests/test_core.py::test_stale_open_purchase_blocks_retry PASSED
cli_anything/porkbun/tests/test_core.py::test_replay_not_counted_twice_against_cap PASSED
cli_anything/porkbun/tests/test_core.py::test_purchase_error_outcome[err0-unknown] PASSED
cli_anything/porkbun/tests/test_core.py::test_purchase_error_outcome[err1-unknown] PASSED
cli_anything/porkbun/tests/test_core.py::test_purchase_error_outcome[err2-failed] PASSED
cli_anything/porkbun/tests/test_core.py::test_second_renew_after_success_gets_new_key PASSED
cli_anything/porkbun/tests/test_core.py::test_failed_row_for_other_request_keeps_reservation PASSED
cli_anything/porkbun/tests/test_full_e2e.py::TestCLISubprocess::test_help PASSED
cli_anything/porkbun/tests/test_full_e2e.py::TestCLISubprocess::test_missing_keys PASSED
cli_anything/porkbun/tests/test_full_e2e.py::TestCLISubprocess::test_live_key_refused_before_network PASSED
cli_anything/porkbun/tests/test_full_e2e.py::TestCLISubprocess::test_auto_renew_dry_run_offline PASSED
cli_anything/porkbun/tests/test_full_e2e.py::TestPublicPricing::test_price_list_com PASSED
cli_anything/porkbun/tests/test_full_e2e.py::TestSandbox::test_buy_flow SKIPPED
======================== 83 passed, 1 skipped in 1.32s =========================
```

Sandbox run: `PORKBUN_API_KEY=pk1_sb_... PORKBUN_SECRET_API_KEY=sk1_sb_... python3 -m pytest cli_anything/porkbun/tests/test_full_e2e.py -v -s`. Results go here once run.
