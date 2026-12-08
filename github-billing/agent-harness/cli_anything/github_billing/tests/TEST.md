# Tests: cli-anything-github-billing

## Part 1: plan

### Unit (`test_core.py`, `test_spendmodel.py`)

Fake HTTP session. No token, no network.

- `core/spendmodel.py`: sum per (item, project), exact total, two currencies refused, empty month = 0, `dec` refuses None / bool / float / NaN / text, month parse, bounds, 3-day settle.
- `core/client.py`: org and user paths, login check (no `../`, `/`, spaces), exactly one account, request params and headers (API version, bearer), `netAmount` used not `grossAmount`, repo kept, item without `netAmount` / `sku` / in-month date → error, no `usageItems` → error, 403/404 hint names enhanced billing, 429 and 5xx retryable, throttled 403 / 429 (remaining 0, retry-after, rate limit message) → `rate_limited`, retryable, no billing hint, network error never shows the token.
- CLI: org month (complete, lines merged, account field), open month estimate, one account required before any call, future month refused, missing token, status.

Checked by breaking rules on purpose (missing `netAmount` read as 0, `grossAmount` summed, date check off, login check off): each fails tests.

### E2E (`test_full_e2e.py`)

- Subprocess, no token: `--help`, missing token → JSON error, bad month → JSON error, no account → JSON error.
- Live (needs `GITHUB_TOKEN`, `CLI_ANYTHING_GITHUB_BILLING_ACCOUNT=org:NAME|user:NAME`): status, last month total = sum of lines, (item, project) unique.

## Part 2: results

```
cli_anything/github_billing/tests/test_core.py::test_usage_path PASSED
cli_anything/github_billing/tests/test_core.py::test_request_shape PASSED
cli_anything/github_billing/tests/test_core.py::test_rows_use_net_amount_and_repo PASSED
cli_anything/github_billing/tests/test_core.py::test_bad_item_is_an_error[bad0] PASSED
cli_anything/github_billing/tests/test_core.py::test_bad_item_is_an_error[bad1] PASSED
cli_anything/github_billing/tests/test_core.py::test_bad_item_is_an_error[bad2] PASSED
cli_anything/github_billing/tests/test_core.py::test_bad_item_is_an_error[bad3] PASSED
cli_anything/github_billing/tests/test_core.py::test_bad_item_is_an_error[not an object] PASSED
cli_anything/github_billing/tests/test_core.py::test_no_usage_items_is_an_error PASSED
cli_anything/github_billing/tests/test_core.py::test_http_errors[404-False-True] PASSED
cli_anything/github_billing/tests/test_core.py::test_http_errors[403-False-True] PASSED
cli_anything/github_billing/tests/test_core.py::test_http_errors[429-True-False] PASSED
cli_anything/github_billing/tests/test_core.py::test_http_errors[503-True-False] PASSED
cli_anything/github_billing/tests/test_core.py::test_network_error_never_shows_token PASSED
cli_anything/github_billing/tests/test_core.py::test_spend_month_org PASSED
cli_anything/github_billing/tests/test_core.py::test_spend_month_open_is_estimate PASSED
cli_anything/github_billing/tests/test_core.py::test_needs_exactly_one_account PASSED
cli_anything/github_billing/tests/test_core.py::test_future_month_refused PASSED
cli_anything/github_billing/tests/test_core.py::test_missing_token PASSED
cli_anything/github_billing/tests/test_core.py::test_status PASSED
cli_anything/github_billing/tests/test_core.py::test_rate_limited_is_retryable_without_billing_hint[403-headers0-body0] PASSED
cli_anything/github_billing/tests/test_core.py::test_rate_limited_is_retryable_without_billing_hint[403-headers1-body1] PASSED
cli_anything/github_billing/tests/test_core.py::test_rate_limited_is_retryable_without_billing_hint[403-headers2-body2] PASSED
cli_anything/github_billing/tests/test_core.py::test_rate_limited_is_retryable_without_billing_hint[429-headers3-body3] PASSED
cli_anything/github_billing/tests/test_full_e2e.py::TestCLISubprocess::test_help_lists_groups PASSED
cli_anything/github_billing/tests/test_full_e2e.py::TestCLISubprocess::test_missing_credentials_is_json_error PASSED
cli_anything/github_billing/tests/test_full_e2e.py::TestCLISubprocess::test_bad_month_is_json_error PASSED
cli_anything/github_billing/tests/test_full_e2e.py::TestCLISubprocess::test_needs_org_or_user PASSED
cli_anything/github_billing/tests/test_full_e2e.py::TestLive::test_status SKIPPED
cli_anything/github_billing/tests/test_full_e2e.py::TestLive::test_spend_last_month_total_is_sum SKIPPED
cli_anything/github_billing/tests/test_spendmodel.py::test_build_sums_per_item_and_project_and_total PASSED
cli_anything/github_billing/tests/test_spendmodel.py::test_build_refuses_two_currencies PASSED
cli_anything/github_billing/tests/test_spendmodel.py::test_build_empty_is_zero_not_error PASSED
cli_anything/github_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[None] PASSED
cli_anything/github_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[True] PASSED
cli_anything/github_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[1.5] PASSED
cli_anything/github_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[abc] PASSED
cli_anything/github_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[NaN] PASSED
cli_anything/github_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[Infinity] PASSED
cli_anything/github_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[bad6] PASSED
cli_anything/github_billing/tests/test_spendmodel.py::test_dec_refuses_non_numbers[bad7] PASSED
cli_anything/github_billing/tests/test_spendmodel.py::test_dec_accepts_int_str_decimal PASSED
cli_anything/github_billing/tests/test_spendmodel.py::test_month_or_now PASSED
cli_anything/github_billing/tests/test_spendmodel.py::test_bounds_and_settled PASSED
======================== 42 passed, 2 skipped in 0.5s =========================
```
