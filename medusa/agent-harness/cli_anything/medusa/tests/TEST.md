# Tests: cli-anything-medusa

## Part 1: plan

### Unit (`test_core.py`)

Fake HTTP session. No network, no key, no backend.

- `core/refunds.py`: picks first payment with enough left (captured - refunded), over any one payment → refused naming the max, uncaptured payment has nothing, missing payment collections / amounts / currency, payment in another currency → refused.
- `core/client.py`: `Basic` auth header, `/admin` base, offset paging by `count`, write outcomes (4xx JSON → failed; 5xx, non-JSON, network → unknown).
- CLI: backend URL (https, http only for localhost, no path, no user info), live backend needs `--live`, refund body (number amount, int when whole, note, `idempotency_key` = audit key), order fetched with payments, dry run sends nothing, refund needs `--yes`, timeout blocks every write naming the key, daily cap, live refund needs caps, fulfill body (items, location, no_notification), bad `--item` refused before any call, bad order id refused, read error never shows the key.

Checked by breaking rules on purpose (planner ignores what is left, currency check off, no idempotency key, URL scheme check off, 5xx read as failed, item quantity check off): each fails tests.

### E2E (`test_full_e2e.py`)

- Subprocess, no network: `--help`, live backend refused before network, bad amount refused, empty audit list.
- Live (needs `MEDUSA_API_KEY`, `MEDUSA_URL` host in `test_stores`): status, order list. Read-only.

## Part 2: results

```
cli_anything/medusa/tests/test_core.py::test_refund_plan PASSED
cli_anything/medusa/tests/test_core.py::test_refund_plan_refuses_unreadable[o0] PASSED
cli_anything/medusa/tests/test_core.py::test_refund_plan_refuses_unreadable[o1] PASSED
cli_anything/medusa/tests/test_core.py::test_refund_plan_refuses_unreadable[o2] PASSED
cli_anything/medusa/tests/test_core.py::test_refund_plan_refuses_unreadable[o3] PASSED
cli_anything/medusa/tests/test_core.py::test_refund_plan_refuses_unreadable[o4] PASSED
cli_anything/medusa/tests/test_core.py::test_refund_plan_refuses_unreadable[None] PASSED
cli_anything/medusa/tests/test_core.py::test_left_sums_every_capture_and_refund PASSED
cli_anything/medusa/tests/test_core.py::test_uncaptured_payment_has_nothing_to_refund PASSED
cli_anything/medusa/tests/test_core.py::test_auth_header_and_paging PASSED
cli_anything/medusa/tests/test_core.py::test_write_outcomes[reply0-failed] PASSED
cli_anything/medusa/tests/test_core.py::test_write_outcomes[reply1-unknown] PASSED
cli_anything/medusa/tests/test_core.py::test_write_outcomes[reply2-unknown] PASSED
cli_anything/medusa/tests/test_core.py::test_write_outcomes[reply3-unknown] PASSED
cli_anything/medusa/tests/test_core.py::test_write_outcomes[reply4-failed] PASSED
cli_anything/medusa/tests/test_core.py::test_backend_url[http://localhost:9000-True] PASSED
cli_anything/medusa/tests/test_core.py::test_backend_url[https://api.x.com-True] PASSED
cli_anything/medusa/tests/test_core.py::test_backend_url[http://api.x.com-False] PASSED
cli_anything/medusa/tests/test_core.py::test_backend_url[https://api.x.com/admin-False] PASSED
cli_anything/medusa/tests/test_core.py::test_backend_url[https://k@api.x.com-False] PASSED
cli_anything/medusa/tests/test_core.py::test_backend_url[-False] PASSED
cli_anything/medusa/tests/test_core.py::test_live_needs_live PASSED
cli_anything/medusa/tests/test_core.py::test_refund_body_has_idempotency_key_and_number PASSED
cli_anything/medusa/tests/test_core.py::test_refund_whole_amount_is_int PASSED
cli_anything/medusa/tests/test_core.py::test_refund_dry_run_and_needs_yes PASSED
cli_anything/medusa/tests/test_core.py::test_refund_timeout_blocks_until_resolved PASSED
cli_anything/medusa/tests/test_core.py::test_daily_cap PASSED
cli_anything/medusa/tests/test_core.py::test_live_refund_needs_caps PASSED
cli_anything/medusa/tests/test_core.py::test_fulfill PASSED
cli_anything/medusa/tests/test_core.py::test_fulfill_bad_item[ordli_1] PASSED
cli_anything/medusa/tests/test_core.py::test_fulfill_bad_item[ordli_1:0] PASSED
cli_anything/medusa/tests/test_core.py::test_fulfill_bad_item[ordli_1:x] PASSED
cli_anything/medusa/tests/test_core.py::test_fulfill_bad_item[../x:1] PASSED
cli_anything/medusa/tests/test_core.py::test_bad_order_id PASSED
cli_anything/medusa/tests/test_core.py::test_read_error_never_shows_key PASSED
cli_anything/medusa/tests/test_core.py::test_non_object_config_and_audit_refused[null] PASSED
cli_anything/medusa/tests/test_core.py::test_non_object_config_and_audit_refused[[]] PASSED
cli_anything/medusa/tests/test_core.py::test_non_object_config_and_audit_refused[3] PASSED
cli_anything/medusa/tests/test_core.py::test_non_object_config_and_audit_refused["x"] PASSED
cli_anything/medusa/tests/test_core.py::test_audit_row_with_bad_amount_refused["abc"] PASSED
cli_anything/medusa/tests/test_core.py::test_audit_row_with_bad_amount_refused["NaN"] PASSED
cli_anything/medusa/tests/test_core.py::test_audit_row_with_bad_amount_refused[{"x": 1}] PASSED
cli_anything/medusa/tests/test_full_e2e.py::TestCLISubprocess::test_help_lists_groups PASSED
cli_anything/medusa/tests/test_full_e2e.py::TestCLISubprocess::test_live_store_refused_before_network PASSED
cli_anything/medusa/tests/test_full_e2e.py::TestCLISubprocess::test_bad_amount_refused_before_network PASSED
cli_anything/medusa/tests/test_full_e2e.py::TestCLISubprocess::test_audit_list_empty PASSED
cli_anything/medusa/tests/test_full_e2e.py::TestLive::test_status SKIPPED
cli_anything/medusa/tests/test_full_e2e.py::TestLive::test_order_list SKIPPED
======================== 46 passed, 2 skipped in 0.5s =========================
```
