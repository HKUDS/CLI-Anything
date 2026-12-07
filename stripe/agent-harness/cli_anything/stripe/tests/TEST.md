# TEST.md: cli-anything-stripe

## Part 1: plan

| File | Count | Needs |
|---|---|---|
| `test_core.py` | 83 | nothing. Fake HTTP session, fake client, Click `CliRunner` |
| `test_attempts.py` | 17 | nothing. Pure functions. One test runs every combination of earlier attempts × key choice (over 14000 cases) |
| `test_full_e2e.py` `TestCLISubprocess` | 5 | installed `cli-anything-stripe` (falls back to `python -m`) |
| `test_full_e2e.py` `TestStripeTestMode` | 4 | `STRIPE_API_KEY=sk_test_...`. Skipped without it. Live keys never used |

### Unit coverage

- `core/attempts.py`: refund cap counts an attempt on every day from start to settlement (open: until settled), rows grouped into attempts (keyless legacy row kept as its own attempt), `decide()` safety rules over every combination of state (pending, unknown, ok, failed) × age (under/over 23h) × request (same / same charge with other params / legacy row / other charge) × key (none, same, other, new): no send past a stale open attempt, no send while another refund of the same charge is unresolved, no second key while one is open, no key reused across requests, no expired key resent, explicit key never swapped. Liveness: new key when nothing logged, replay of a fresh open attempt, new write after a success. DELETE gets an audit id and no key. Cap sum: open reserved, failed dropped, reserved max kept on replay, refund id counted once, replayed key excluded. Checked by breaking 4 rules on purpose: each one fails the test.
- `core/money.py`: 2/0/3-decimal conversion, rejects extra decimals, zero, negative, junk.
- `core/client.py`: bracket encoding (nested dict, list, bool, None), auth + idempotency headers, GET query vs POST body, error mapping (status, code, message), network failure → `StripeError` status 0, paging via `starting_after`, `--limit` stops early, missing key message.
- `core/guard.py`: key prefix to mode, `pk_` refused, live key without `--live` refused, test key with `--live` refused, live refund without caps refused, per-refund and daily caps, config load + lowercase currencies, audit log append/read/daily sum (live only, ok only), cap sum delegated to the attempt model.
- `core/reports.py`: interval normalization, status filter (active + past_due only), per-currency grouping, one-time items skipped, churn window + rate, empty churn.
- `stripe_cli.py`: JSON errors, live block before network, dry run sends nothing (with and without key), audit entry on write, live write needs `--yes`, price amount conversion, payment link body, refund needs `--yes`, refund dry run shows amount, refund over cap blocked before POST, refund needs exactly one source, refund headroom uses the captured amount, `audit resolve` under the spend lock, a legacy open refund row (no request id, or no scope) blocks refunds until `audit resolve`, a refund with another amount or reason refused while a refund of the same charge is unresolved, `--idempotency-key` override reaches the POST, refused for another request or once first used over 23h ago (even after a success), or while another key of the same refund is open, every write decides + sends under one lock, subscription cancel now (DELETE, no idempotency key, timed-out DELETE settled via `audit_key`) vs at period end, list output, MRR and churn reports, status balance formatting, audit list.

### E2E scenarios

- **Subprocess, no key.** `--help` lists groups. Dry run returns JSON with no key. Missing key → JSON error, exit 1. Live key → refused before network. Publishable key → refused.
- **Sell flow, Stripe test mode.** Simulates a solo dev launching a $9.99/month plan. product create → price create (checks `unit_amount == 999`, monthly) → payment-link create (checks `https://buy.stripe.com/` URL, prints it) → price list contains price → payment-link deactivate → product archive → audit log has the 5 actions in order.
- **Status, MRR** against the real account.
- **Unknown PaymentIntent** → clean JSON error naming the id.

## Part 2: results

Run on macOS, Python 3.14, no Stripe key (test-mode class skipped). Installed command used (`CLI_ANYTHING_FORCE_INSTALLED=1`).

```
cli_anything/stripe/tests/test_attempts.py::test_decide_never_double_writes PASSED
cli_anything/stripe/tests/test_attempts.py::test_liveness PASSED
cli_anything/stripe/tests/test_attempts.py::test_delete_gets_audit_id_and_no_key PASSED
cli_anything/stripe/tests/test_attempts.py::test_refund_total[specs0-100] PASSED
cli_anything/stripe/tests/test_attempts.py::test_refund_total[specs1-100] PASSED
cli_anything/stripe/tests/test_attempts.py::test_refund_total[specs2-0] PASSED
cli_anything/stripe/tests/test_attempts.py::test_refund_total[specs3-700] PASSED
cli_anything/stripe/tests/test_attempts.py::test_refund_total[specs4-300] PASSED
cli_anything/stripe/tests/test_attempts.py::test_refund_total[specs5-300] PASSED
cli_anything/stripe/tests/test_attempts.py::test_refund_total_counts_every_day_a_refund_could_happen[rows0-2026-12-07-500] PASSED
cli_anything/stripe/tests/test_attempts.py::test_refund_total_counts_every_day_a_refund_could_happen[rows1-2026-12-06-500] PASSED
cli_anything/stripe/tests/test_attempts.py::test_refund_total_counts_every_day_a_refund_could_happen[rows2-2026-12-07-500] PASSED
cli_anything/stripe/tests/test_attempts.py::test_refund_total_counts_every_day_a_refund_could_happen[rows3-2026-12-08-500] PASSED
cli_anything/stripe/tests/test_attempts.py::test_refund_total_counts_every_day_a_refund_could_happen[rows4-2026-12-07-0] PASSED
cli_anything/stripe/tests/test_attempts.py::test_refund_total_counts_every_day_a_refund_could_happen[rows5-2026-12-07-0] PASSED
cli_anything/stripe/tests/test_attempts.py::test_refund_total_counts_every_day_a_refund_could_happen[rows6-2026-12-07-0] PASSED
cli_anything/stripe/tests/test_attempts.py::test_refund_total_excludes_replayed_key PASSED
cli_anything/stripe/tests/test_core.py::test_to_minor_two_decimal PASSED
cli_anything/stripe/tests/test_core.py::test_to_minor_zero_decimal PASSED
cli_anything/stripe/tests/test_core.py::test_to_minor_three_decimal PASSED
cli_anything/stripe/tests/test_core.py::test_to_minor_rejects_extra_precision_and_negative PASSED
cli_anything/stripe/tests/test_core.py::test_format_minor PASSED
cli_anything/stripe/tests/test_core.py::test_encode_params_nested PASSED
cli_anything/stripe/tests/test_core.py::test_request_sends_auth_and_idempotency PASSED
cli_anything/stripe/tests/test_core.py::test_get_uses_query_params PASSED
cli_anything/stripe/tests/test_core.py::test_request_maps_error PASSED
cli_anything/stripe/tests/test_core.py::test_list_all_pages PASSED
cli_anything/stripe/tests/test_core.py::test_list_all_respects_limit PASSED
cli_anything/stripe/tests/test_core.py::test_get_api_key PASSED
cli_anything/stripe/tests/test_core.py::test_key_mode PASSED
cli_anything/stripe/tests/test_core.py::test_check_mode_blocks_live_without_flag PASSED
cli_anything/stripe/tests/test_core.py::test_check_refund_live_requires_cap PASSED
cli_anything/stripe/tests/test_core.py::test_check_refund_caps PASSED
cli_anything/stripe/tests/test_core.py::test_guard_config_load PASSED
cli_anything/stripe/tests/test_core.py::test_audit_log_roundtrip_and_daily_sum PASSED
cli_anything/stripe/tests/test_core.py::test_new_key_random PASSED
cli_anything/stripe/tests/test_core.py::test_monthly_amount PASSED
cli_anything/stripe/tests/test_core.py::test_mrr_filters_status_and_groups_currency PASSED
cli_anything/stripe/tests/test_core.py::test_mrr_skips_items_without_recurring_price PASSED
cli_anything/stripe/tests/test_core.py::test_churn PASSED
cli_anything/stripe/tests/test_core.py::test_churn_empty PASSED
cli_anything/stripe/tests/test_core.py::test_missing_key_is_json_error PASSED
cli_anything/stripe/tests/test_core.py::test_live_key_blocked PASSED
cli_anything/stripe/tests/test_core.py::test_product_create_dry_run_sends_nothing PASSED
cli_anything/stripe/tests/test_core.py::test_dry_run_works_without_key PASSED
cli_anything/stripe/tests/test_core.py::test_product_create_sends_idempotency_and_audits PASSED
cli_anything/stripe/tests/test_core.py::test_live_write_needs_yes PASSED
cli_anything/stripe/tests/test_core.py::test_price_create_converts_amount PASSED
cli_anything/stripe/tests/test_core.py::test_price_create_bad_amount PASSED
cli_anything/stripe/tests/test_core.py::test_payment_link_create PASSED
cli_anything/stripe/tests/test_core.py::test_refund_needs_yes PASSED
cli_anything/stripe/tests/test_core.py::test_refund_dry_run_shows_amount PASSED
cli_anything/stripe/tests/test_core.py::test_refund_with_yes_writes_audit PASSED
cli_anything/stripe/tests/test_core.py::test_refund_over_cap_blocked PASSED
cli_anything/stripe/tests/test_core.py::test_refund_requires_exactly_one_source PASSED
cli_anything/stripe/tests/test_core.py::test_subscription_cancel_at_period_end PASSED
cli_anything/stripe/tests/test_core.py::test_subscription_cancel_now_uses_delete_without_idem_key PASSED
cli_anything/stripe/tests/test_core.py::test_timed_out_delete_can_be_resolved PASSED
cli_anything/stripe/tests/test_core.py::test_product_list PASSED
cli_anything/stripe/tests/test_core.py::test_report_mrr PASSED
cli_anything/stripe/tests/test_core.py::test_report_churn PASSED
cli_anything/stripe/tests/test_core.py::test_status PASSED
cli_anything/stripe/tests/test_core.py::test_audit_list PASSED
cli_anything/stripe/tests/test_core.py::test_network_error_becomes_stripe_error PASSED
cli_anything/stripe/tests/test_core.py::test_refund_custom_idempotency_key PASSED
cli_anything/stripe/tests/test_core.py::test_isk_ugx_whole_units_times_100 PASSED
cli_anything/stripe/tests/test_core.py::test_spend_lock_is_exclusive PASSED
cli_anything/stripe/tests/test_core.py::test_refund_cap_check_and_post_inside_lock PASSED
cli_anything/stripe/tests/test_core.py::test_mrr_uses_unit_amount_decimal PASSED
cli_anything/stripe/tests/test_core.py::test_mrr_skips_metered_and_tiered_and_counts_them PASSED
cli_anything/stripe/tests/test_core.py::test_refunded_today_dedups_replayed_refund_id PASSED
cli_anything/stripe/tests/test_core.py::test_refunded_today_counts_unknown_until_settled PASSED
cli_anything/stripe/tests/test_core.py::test_refund_network_error_audited_as_unknown PASSED
cli_anything/stripe/tests/test_core.py::test_refund_4xx_audited_as_failed PASSED
cli_anything/stripe/tests/test_core.py::test_refund_payment_intent_uses_charge_balance PASSED
cli_anything/stripe/tests/test_core.py::test_refunded_today_full_refund_replay_keeps_reserved_amount PASSED
cli_anything/stripe/tests/test_core.py::test_refunded_today_pending_and_unknown_same_key_count_once PASSED
cli_anything/stripe/tests/test_core.py::test_refund_logs_stripe_returned_amount PASSED
cli_anything/stripe/tests/test_core.py::test_refund_not_sent_when_audit_unwritable PASSED
cli_anything/stripe/tests/test_core.py::test_retry_after_midnight_reuses_unsettled_key PASSED
cli_anything/stripe/tests/test_core.py::test_stale_open_refund_blocks_retry PASSED
cli_anything/stripe/tests/test_core.py::test_non_refund_write_decides_and_sends_under_lock PASSED
cli_anything/stripe/tests/test_core.py::test_stale_open_product_create_refused PASSED
cli_anything/stripe/tests/test_core.py::test_audit_resolve_unblocks_stale_refund PASSED
cli_anything/stripe/tests/test_core.py::test_same_key_retry_not_counted_twice_against_cap PASSED
cli_anything/stripe/tests/test_core.py::test_delete_write_logged_pending_first PASSED
cli_anything/stripe/tests/test_core.py::test_new_command_after_success_gets_new_key PASSED
cli_anything/stripe/tests/test_core.py::test_explicit_key_used_for_other_request_refused PASSED
cli_anything/stripe/tests/test_core.py::test_explicit_stale_key_refused PASSED
cli_anything/stripe/tests/test_core.py::test_explicit_key_of_old_success_refused PASSED
cli_anything/stripe/tests/test_core.py::test_new_explicit_key_refused_while_attempt_open PASSED
cli_anything/stripe/tests/test_core.py::test_refund_with_other_amount_refused_while_same_charge_unresolved PASSED
cli_anything/stripe/tests/test_core.py::test_legacy_open_refund_blocks_refunds_until_resolved PASSED
cli_anything/stripe/tests/test_core.py::test_audit_resolve_runs_under_spend_lock PASSED
cli_anything/stripe/tests/test_core.py::test_refund_row_without_scope_blocks_other_refunds PASSED
cli_anything/stripe/tests/test_core.py::test_refund_headroom_uses_captured_amount PASSED
cli_anything/stripe/tests/test_core.py::test_failed_row_for_other_request_keeps_reservation PASSED
cli_anything/stripe/tests/test_core.py::test_explicit_key_replay_of_success_not_counted_twice PASSED
cli_anything/stripe/tests/test_core.py::test_2xx_without_json_is_unknown_not_ok PASSED
cli_anything/stripe/tests/test_core.py::test_reply_without_id_is_unknown PASSED
cli_anything/stripe/tests/test_full_e2e.py::TestCLISubprocess::test_help PASSED
cli_anything/stripe/tests/test_full_e2e.py::TestCLISubprocess::test_dry_run_without_key PASSED
cli_anything/stripe/tests/test_full_e2e.py::TestCLISubprocess::test_missing_key_error_is_json PASSED
cli_anything/stripe/tests/test_full_e2e.py::TestCLISubprocess::test_live_key_refused_before_network PASSED
cli_anything/stripe/tests/test_full_e2e.py::TestCLISubprocess::test_publishable_key_refused PASSED
cli_anything/stripe/tests/test_full_e2e.py::TestStripeTestMode::test_status SKIPPED
cli_anything/stripe/tests/test_full_e2e.py::TestStripeTestMode::test_sell_flow SKIPPED
cli_anything/stripe/tests/test_full_e2e.py::TestStripeTestMode::test_report_mrr SKIPPED
cli_anything/stripe/tests/test_full_e2e.py::TestStripeTestMode::test_refund_unknown_payment_intent_fails_cleanly SKIPPED
======================== 105 passed, 4 skipped in 0.48s ========================
```

Test-mode run: `STRIPE_API_KEY=sk_test_... python3 -m pytest cli_anything/stripe/tests/test_full_e2e.py -v -s`. Results go here once run with a test key.
