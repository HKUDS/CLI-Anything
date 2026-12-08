# Tests: cli-anything-openai-billing

## Part 1: plan

### Unit (`test_core.py`, `test_spendmodel.py`)

Fake HTTP session. No key, no network.

- `core/spendmodel.py`: sum per (item, project), exact total = sum of lines, two currencies refused, empty month = 0, `dec` refuses None / bool / float / NaN / Infinity / text, month parse, month bounds, 3-day settle.
- `core/client.py`: pages follow `next_page` with the same params, `group_by` and `bucket_width` sent, broken page (no `has_more`, no cursor, no data, bucket without results) → error, JSON numbers parsed as Decimal (0.1 + 0.2 = 0.3), lower-case currency upper-cased, result without usable amount → error, null line item / project kept, 401 hint names Admin key, 429 and 5xx retryable, network error never shows the key.
- CLI: closed month (complete, lines merged, time window), open month estimate, future month refused before any call, two currencies refused, a 5xx on page 2 gives no total, missing key, status.

Checked by breaking rules on purpose (amount missing read as 0, `has_more` missing read as false, currency check off): each fails tests.

### E2E (`test_full_e2e.py`)

- Subprocess, no key: `--help`, missing key → JSON error, bad month → JSON error.
- Live (needs `OPENAI_ADMIN_KEY`): status, last month total = sum of lines, (item, project) unique.

## Part 2: results

```
cli_anything/openai_billing/tests/test_core.py::test_pages_follow_next_page_with_same_params PASSED
cli_anything/openai_billing/tests/test_core.py::test_broken_page_is_an_error[reply0] PASSED
cli_anything/openai_billing/tests/test_core.py::test_broken_page_is_an_error[reply1] PASSED
cli_anything/openai_billing/tests/test_core.py::test_broken_page_is_an_error[reply2] PASSED
cli_anything/openai_billing/tests/test_core.py::test_broken_page_is_an_error[reply3] PASSED
cli_anything/openai_billing/tests/test_core.py::test_amount_is_decimal_never_float PASSED
cli_anything/openai_billing/tests/test_core.py::test_result_without_usable_amount_is_an_error[bad0] PASSED
cli_anything/openai_billing/tests/test_core.py::test_result_without_usable_amount_is_an_error[bad1] PASSED
cli_anything/openai_billing/tests/test_core.py::test_result_without_usable_amount_is_an_error[bad2] PASSED
cli_anything/openai_billing/tests/test_core.py::test_result_without_usable_amount_is_an_error[bad3] PASSED
cli_anything/openai_billing/tests/test_core.py::test_null_line_item_and_project_kept_not_dropped PASSED
cli_anything/openai_billing/tests/test_core.py::test_http_errors PASSED
cli_anything/openai_billing/tests/test_core.py::test_network_error_never_shows_key PASSED
cli_anything/openai_billing/tests/test_core.py::test_spend_month_closed PASSED
cli_anything/openai_billing/tests/test_core.py::test_spend_month_open_is_estimate PASSED
cli_anything/openai_billing/tests/test_core.py::test_spend_month_future_refused PASSED
cli_anything/openai_billing/tests/test_core.py::test_two_currencies_refused PASSED
cli_anything/openai_billing/tests/test_core.py::test_partial_pages_never_give_a_total PASSED
cli_anything/openai_billing/tests/test_core.py::test_missing_key PASSED
cli_anything/openai_billing/tests/test_core.py::test_status PASSED
cli_anything/openai_billing/tests/test_full_e2e.py::TestCLISubprocess::test_help_lists_groups PASSED
cli_anything/openai_billing/tests/test_full_e2e.py::TestCLISubprocess::test_missing_credentials_is_json_error PASSED
cli_anything/openai_billing/tests/test_full_e2e.py::TestCLISubprocess::test_bad_month_is_json_error PASSED
cli_anything/openai_billing/tests/test_full_e2e.py::TestLive::test_status SKIPPED
cli_anything/openai_billing/tests/test_full_e2e.py::TestLive::test_spend_last_month_total_is_sum SKIPPED
cli_anything/openai_billing/tests/test_spendmodel.py::test_build_sums_per_item_and_project_and_total PASSED
cli_anything/openai_billing/tests/test_spendmodel.py::test_build_refuses_two_currencies PASSED
cli_anything/openai_billing/tests/test_spendmodel.py::test_build_empty_is_zero_not_error PASSED
cli_anything/openai_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[None] PASSED
cli_anything/openai_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[True] PASSED
cli_anything/openai_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[1.5] PASSED
cli_anything/openai_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[abc] PASSED
cli_anything/openai_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[NaN] PASSED
cli_anything/openai_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[Infinity] PASSED
cli_anything/openai_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[bad6] PASSED
cli_anything/openai_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[bad7] PASSED
cli_anything/openai_billing/tests/test_spendmodel.py::test_dec_accepts_int_str_decimal PASSED
cli_anything/openai_billing/tests/test_spendmodel.py::test_month_or_now PASSED
cli_anything/openai_billing/tests/test_spendmodel.py::test_bounds_and_settled PASSED
======================== 37 passed, 2 skipped in 0.5s =========================
```
