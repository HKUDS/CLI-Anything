# Tests: cli-anything-woocommerce

## Part 1: plan

### Unit (`test_core.py`)

Fake HTTP session. No network, no keys, no store.

- `core/refunds.py`: left after earlier refunds (negative totals), over what is left → refused, pending / refunded order refused, missing total / refunds / currency, bad refund total → refused.
- `core/client.py`: paging via `X-WP-TotalPages`, `per_page` 100, Basic auth, write outcomes (4xx JSON → failed; 5xx, non-JSON, network → unknown), read error never shows keys.
- CLI: store URL must be https with no user info or query, live store needs `--live`, status, refund body (`api_refund` true, `api_restock` false, reason), `--manual`, refund dry run shows `blocked_by` and sends nothing, refund needs `--yes`, 5xx blocks every write naming the key until `audit resolve`, refund over what is left refused before any write, live refund needs caps, complete only from processing / on-hold, customer note needs `--yes` and private note doesn't, checkout link body (pending, unpaid) + `payment_url`, missing `payment_url` → warning, bad ids refused before any call.

Checked by breaking rules on purpose (over-left check off, status check off, refund restocks and ignores `--manual`, https check off, 5xx read as failed, customer note without `--yes`): each fails tests.

### E2E (`test_full_e2e.py`)

- Subprocess, no network: `--help`, live store refused before network, bad amount refused, empty audit list.
- Live (needs `WOOCOMMERCE_KEY`, `WOOCOMMERCE_SECRET`, `WOOCOMMERCE_URL` host in `test_stores`): status, order list. Read-only.

## Part 2: results

```
cli_anything/woocommerce/tests/test_core.py::test_refund_plan_left_after_earlier_refunds PASSED
cli_anything/woocommerce/tests/test_core.py::test_refund_plan_refuses_unreadable_or_wrong_state[o0] PASSED
cli_anything/woocommerce/tests/test_core.py::test_refund_plan_refuses_unreadable_or_wrong_state[o1] PASSED
cli_anything/woocommerce/tests/test_core.py::test_refund_plan_refuses_unreadable_or_wrong_state[o2] PASSED
cli_anything/woocommerce/tests/test_core.py::test_refund_plan_refuses_unreadable_or_wrong_state[o3] PASSED
cli_anything/woocommerce/tests/test_core.py::test_refund_plan_refuses_unreadable_or_wrong_state[o4] PASSED
cli_anything/woocommerce/tests/test_core.py::test_refund_plan_refuses_unreadable_or_wrong_state[o5] PASSED
cli_anything/woocommerce/tests/test_core.py::test_refund_plan_refuses_unreadable_or_wrong_state[None] PASSED
cli_anything/woocommerce/tests/test_core.py::test_list_all_pages_and_auth PASSED
cli_anything/woocommerce/tests/test_core.py::test_list_all_keeps_per_page_across_pages PASSED
cli_anything/woocommerce/tests/test_core.py::test_write_outcomes[reply0-failed] PASSED
cli_anything/woocommerce/tests/test_core.py::test_write_outcomes[reply1-unknown] PASSED
cli_anything/woocommerce/tests/test_core.py::test_write_outcomes[reply2-unknown] PASSED
cli_anything/woocommerce/tests/test_core.py::test_write_outcomes[reply3-unknown] PASSED
cli_anything/woocommerce/tests/test_core.py::test_write_outcomes[reply4-failed] PASSED
cli_anything/woocommerce/tests/test_core.py::test_read_error_never_shows_keys PASSED
cli_anything/woocommerce/tests/test_core.py::test_store_url_must_be_https[http://shop.example.com] PASSED
cli_anything/woocommerce/tests/test_core.py::test_store_url_must_be_https[shop.example.com] PASSED
cli_anything/woocommerce/tests/test_core.py::test_store_url_must_be_https[https://u:p@shop.example.com] PASSED
cli_anything/woocommerce/tests/test_core.py::test_store_url_must_be_https[https://shop.example.com?consumer_key=x] PASSED
cli_anything/woocommerce/tests/test_core.py::test_store_url_must_be_https[] PASSED
cli_anything/woocommerce/tests/test_core.py::test_live_store_needs_live PASSED
cli_anything/woocommerce/tests/test_core.py::test_status PASSED
cli_anything/woocommerce/tests/test_core.py::test_refund_gateway_by_default_no_restock PASSED
cli_anything/woocommerce/tests/test_core.py::test_refund_manual PASSED
cli_anything/woocommerce/tests/test_core.py::test_refund_dry_run_and_yes PASSED
cli_anything/woocommerce/tests/test_core.py::test_refund_5xx_blocks_until_resolved PASSED
cli_anything/woocommerce/tests/test_core.py::test_refund_over_left_refused_before_write PASSED
cli_anything/woocommerce/tests/test_core.py::test_live_refund_needs_caps PASSED
cli_anything/woocommerce/tests/test_core.py::test_order_complete PASSED
cli_anything/woocommerce/tests/test_core.py::test_customer_note_needs_yes_private_note_does_not PASSED
cli_anything/woocommerce/tests/test_core.py::test_checkout_link PASSED
cli_anything/woocommerce/tests/test_core.py::test_checkout_link_without_payment_url_warns PASSED
cli_anything/woocommerce/tests/test_core.py::test_bad_ids_refused PASSED
cli_anything/woocommerce/tests/test_core.py::test_non_object_config_and_audit_refused[null] PASSED
cli_anything/woocommerce/tests/test_core.py::test_non_object_config_and_audit_refused[[]] PASSED
cli_anything/woocommerce/tests/test_core.py::test_non_object_config_and_audit_refused[3] PASSED
cli_anything/woocommerce/tests/test_core.py::test_non_object_config_and_audit_refused["x"] PASSED
cli_anything/woocommerce/tests/test_core.py::test_audit_row_with_bad_amount_refused["abc"] PASSED
cli_anything/woocommerce/tests/test_core.py::test_audit_row_with_bad_amount_refused["NaN"] PASSED
cli_anything/woocommerce/tests/test_core.py::test_audit_row_with_bad_amount_refused[{"x": 1}] PASSED
cli_anything/woocommerce/tests/test_full_e2e.py::TestCLISubprocess::test_help_lists_groups PASSED
cli_anything/woocommerce/tests/test_full_e2e.py::TestCLISubprocess::test_live_store_refused_before_network PASSED
cli_anything/woocommerce/tests/test_full_e2e.py::TestCLISubprocess::test_bad_amount_refused_before_network PASSED
cli_anything/woocommerce/tests/test_full_e2e.py::TestCLISubprocess::test_audit_list_empty PASSED
cli_anything/woocommerce/tests/test_full_e2e.py::TestLive::test_status SKIPPED
cli_anything/woocommerce/tests/test_full_e2e.py::TestLive::test_order_list SKIPPED
======================== 45 passed, 2 skipped in 0.5s =========================
```
