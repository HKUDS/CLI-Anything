# Tests: cli-anything-shopify

## Part 1: plan

### Unit (`test_core.py`)

Fake GraphQL session. No network, no token, no store.

- `core/refunds.py`: picks the first payment with enough left, failed refunds ignored, CAPTURE counts, more than any one payment → refused naming the max and order total, refund without parent / missing amount / second currency / no transactions → refused.
- `core/client.py`: URL with pinned version, token header, THROTTLED read retryable, network error never shows the token, write outcomes (userErrors, THROTTLED, 4xx → failed; GraphQL error during execution, 5xx, no payload, network → unknown), id parsing (number or gid, wrong kind refused).
- `core/storeguard.py` through the CLI: live store needs `--live` even to read, `--live` on a test store refused, refund dry run sends nothing and shows `blocked_by`, refund needs `--yes`, refund sends `@idempotent(key:)` = audit key with exact transaction input, `pending` + `ok` rows, timeout → every write (fulfill too) refused naming the key until `audit resolve`, userErrors → failed and not blocking, daily cap counts ok + open not failed, live refund without caps refused, bad amounts refused before any call, unreadable audit → no write, resolve unknown key, missing env, store name check, bad config.
- Commands: status, order list paging, fulfill only OPEN / IN_PROGRESS fulfillment orders with tracking, nothing open → refused, checkout link input + invoice URL, live checkout link needs `--yes`, cut lists: `order get` names truncated line items, refund refused when transactions fill the read (planner check, dry run too), fulfill refused when fulfillment orders have more pages, product list flags truncated variants with the real count.

Checked by breaking rules on purpose (open-attempt rule off, failed counted in daily cap, live caps not required, no `pending` row, every GraphQL error read as failed, planner ignores what is left, live write without `--yes`, live store without `--live`): each fails tests.

### E2E (`test_full_e2e.py`)

- Subprocess, no network: `--help`, live store refused before network, bad amount refused, empty audit list.
- Live (needs `SHOPIFY_ACCESS_TOKEN`, `SHOPIFY_STORE` in `test_stores`): status, order list. Read-only.

## Part 2: results

```
cli_anything/shopify/tests/test_core.py::test_refund_plan_refuses_other_presentment_currency[EUR] PASSED
cli_anything/shopify/tests/test_core.py::test_refund_plan_refuses_other_presentment_currency[None] PASSED
cli_anything/shopify/tests/test_core.py::test_gid PASSED
cli_anything/shopify/tests/test_core.py::test_refund_plan_picks_payment_with_enough_left PASSED
cli_anything/shopify/tests/test_core.py::test_refund_plan_refuses_over_any_one_payment PASSED
cli_anything/shopify/tests/test_core.py::test_refund_plan_unreadable_order_refused[txs0] PASSED
cli_anything/shopify/tests/test_core.py::test_refund_plan_unreadable_order_refused[txs1] PASSED
cli_anything/shopify/tests/test_core.py::test_refund_plan_unreadable_order_refused[txs2] PASSED
cli_anything/shopify/tests/test_core.py::test_refund_plan_unreadable_order_refused[None] PASSED
cli_anything/shopify/tests/test_core.py::test_query_shape_and_errors PASSED
cli_anything/shopify/tests/test_core.py::test_mutation_outcomes[reply0-failed] PASSED
cli_anything/shopify/tests/test_core.py::test_mutation_outcomes[reply1-failed] PASSED
cli_anything/shopify/tests/test_core.py::test_mutation_outcomes[reply2-unknown] PASSED
cli_anything/shopify/tests/test_core.py::test_mutation_outcomes[reply3-failed] PASSED
cli_anything/shopify/tests/test_core.py::test_mutation_outcomes[reply4-unknown] PASSED
cli_anything/shopify/tests/test_core.py::test_mutation_outcomes[reply5-unknown] PASSED
cli_anything/shopify/tests/test_core.py::test_mutation_outcomes[reply6-unknown] PASSED
cli_anything/shopify/tests/test_core.py::test_live_store_needs_live_flag_even_to_read PASSED
cli_anything/shopify/tests/test_core.py::test_live_flag_on_test_store_refused PASSED
cli_anything/shopify/tests/test_core.py::test_status PASSED
cli_anything/shopify/tests/test_core.py::test_order_list_pages PASSED
cli_anything/shopify/tests/test_core.py::test_refund_dry_run_sends_nothing_and_shows_caps PASSED
cli_anything/shopify/tests/test_core.py::test_refund_needs_yes PASSED
cli_anything/shopify/tests/test_core.py::test_refund_sends_idempotent_key_and_audits PASSED
cli_anything/shopify/tests/test_core.py::test_refund_timeout_blocks_every_write_until_resolved PASSED
cli_anything/shopify/tests/test_core.py::test_user_errors_are_failed_and_do_not_block PASSED
cli_anything/shopify/tests/test_core.py::test_daily_cap_counts_open_and_ok_not_failed PASSED
cli_anything/shopify/tests/test_core.py::test_live_refund_needs_caps PASSED
cli_anything/shopify/tests/test_core.py::test_bad_amount_refused_before_any_call PASSED
cli_anything/shopify/tests/test_core.py::test_fulfill_only_open_fulfillment_orders PASSED
cli_anything/shopify/tests/test_core.py::test_fulfill_nothing_open PASSED
cli_anything/shopify/tests/test_core.py::test_checkout_link PASSED
cli_anything/shopify/tests/test_core.py::test_checkout_link_live_needs_yes PASSED
cli_anything/shopify/tests/test_core.py::test_unreadable_audit_blocks_writes PASSED
cli_anything/shopify/tests/test_core.py::test_resolve_errors PASSED
cli_anything/shopify/tests/test_core.py::test_missing_env PASSED
cli_anything/shopify/tests/test_core.py::test_bad_config[bad0] PASSED
cli_anything/shopify/tests/test_core.py::test_bad_config[bad1] PASSED
cli_anything/shopify/tests/test_core.py::test_bad_config[bad2] PASSED
cli_anything/shopify/tests/test_core.py::test_non_object_config_and_audit_refused[null] PASSED
cli_anything/shopify/tests/test_core.py::test_non_object_config_and_audit_refused[[]] PASSED
cli_anything/shopify/tests/test_core.py::test_non_object_config_and_audit_refused[3] PASSED
cli_anything/shopify/tests/test_core.py::test_non_object_config_and_audit_refused["x"] PASSED
cli_anything/shopify/tests/test_core.py::test_audit_row_with_bad_amount_refused["abc"] PASSED
cli_anything/shopify/tests/test_core.py::test_audit_row_with_bad_amount_refused["NaN"] PASSED
cli_anything/shopify/tests/test_core.py::test_audit_row_with_bad_amount_refused[{"x": 1}] PASSED
cli_anything/shopify/tests/test_core.py::test_order_get_reports_truncated_lists PASSED
cli_anything/shopify/tests/test_core.py::test_refund_refused_when_transactions_may_be_cut PASSED
cli_anything/shopify/tests/test_core.py::test_fulfill_refused_when_fulfillment_orders_cut PASSED
cli_anything/shopify/tests/test_core.py::test_product_list_flags_truncated_variants PASSED
cli_anything/shopify/tests/test_full_e2e.py::TestCLISubprocess::test_help_lists_groups PASSED
cli_anything/shopify/tests/test_full_e2e.py::TestCLISubprocess::test_live_store_refused_before_network PASSED
cli_anything/shopify/tests/test_full_e2e.py::TestCLISubprocess::test_bad_amount_refused_before_network PASSED
cli_anything/shopify/tests/test_full_e2e.py::TestCLISubprocess::test_audit_list_empty PASSED
cli_anything/shopify/tests/test_full_e2e.py::TestLive::test_status SKIPPED
cli_anything/shopify/tests/test_full_e2e.py::TestLive::test_order_list SKIPPED
======================== 54 passed, 2 skipped in 0.5s =========================
```
