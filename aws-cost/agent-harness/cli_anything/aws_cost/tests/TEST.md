# Tests: cli-anything-aws-cost

## Part 1: plan

### Unit (`test_core.py`, `test_spendmodel.py`)

Fake boto3 clients. No AWS, no credentials, no charges.

- `core/spendmodel.py`: sum per (item, project), exact total, two currencies refused, empty month = 0, `dec` refuses None / bool / float / NaN / text, month parse, bounds, 3-day settle.
- `core/client.py`: request shape (UTC month, MONTHLY, NetUnblendedCost, SERVICE + TAG), `NextPageToken`, tag value and untagged → null, `Estimated` read, broken reply (no `ResultsByTime` / `Groups` / bool `Estimated` / metric / unit, wrong key count, other tag key) → error.
- Guard: log row on disk before each request, cache hit sends nothing, open month cached 6 h then refetched, closed but `Estimated` not final, `--refresh`, cap 0 refuses before any call and writes no log, cap hit mid-pagination → no total and no cache, cap counts today only, unreadable log fails closed, unwritable log sends nothing, dry run sends nothing and shows a cache hit, `RequestChangedException` / `InvalidNextTokenException` / throttling / network on page 2 → no total, no cache, both pages counted, no credentials → hint, tag key change → new cache key, other account → cache miss (and a file holding another account is a miss), bad STS account refused before any call, CE client has no automatic retries, pages after UTC midnight counted and stamped on the new day, bad config refused before any call.
- CLI: future month refused, status sends no Cost Explorer request, audit list.

Checked by breaking rules on purpose (cap check off, log after call, `Estimated` ignored, cache TTL off, bad log line skipped, tag key check off): each fails tests.

### E2E (`test_full_e2e.py`)

- Subprocess, no credentials (HOME, AWS config files, instance metadata all isolated): `--help`, missing credentials → `no_credentials` JSON error, bad month → JSON error, dry run without credentials → `no_credentials` and no log.
- Live (`CLI_ANYTHING_AWS_COST_LIVE=1` + AWS credentials): status, last month with its own home and a cap of 2 (max $0.02), total = sum, (item, project) unique, second run is a cache hit.

## Part 2: results

```
cli_anything/aws_cost/tests/test_core.py::test_request_shape PASSED
cli_anything/aws_cost/tests/test_core.py::test_rows_tag_value_and_untagged PASSED
cli_anything/aws_cost/tests/test_core.py::test_broken_reply_is_an_error[bad0] PASSED
cli_anything/aws_cost/tests/test_core.py::test_broken_reply_is_an_error[bad1] PASSED
cli_anything/aws_cost/tests/test_core.py::test_broken_reply_is_an_error[bad2] PASSED
cli_anything/aws_cost/tests/test_core.py::test_broken_reply_is_an_error[bad3] PASSED
cli_anything/aws_cost/tests/test_core.py::test_broken_reply_is_an_error[bad4] PASSED
cli_anything/aws_cost/tests/test_core.py::test_broken_reply_is_an_error[bad5] PASSED
cli_anything/aws_cost/tests/test_core.py::test_broken_reply_is_an_error[bad6] PASSED
cli_anything/aws_cost/tests/test_core.py::test_broken_reply_is_an_error[bad7] PASSED
cli_anything/aws_cost/tests/test_core.py::test_fetch_logs_before_call_and_caches PASSED
cli_anything/aws_cost/tests/test_core.py::test_open_month_cached_6h_then_refetched PASSED
cli_anything/aws_cost/tests/test_core.py::test_closed_but_estimated_month_not_final PASSED
cli_anything/aws_cost/tests/test_core.py::test_refresh_skips_cache PASSED
cli_anything/aws_cost/tests/test_core.py::test_cap_refuses_before_any_call PASSED
cli_anything/aws_cost/tests/test_core.py::test_cap_mid_pagination_gives_no_total_and_no_cache PASSED
cli_anything/aws_cost/tests/test_core.py::test_cap_counts_today_only PASSED
cli_anything/aws_cost/tests/test_core.py::test_unreadable_log_fails_closed PASSED
cli_anything/aws_cost/tests/test_core.py::test_unwritable_log_sends_nothing PASSED
cli_anything/aws_cost/tests/test_core.py::test_dry_run_sends_nothing PASSED
cli_anything/aws_cost/tests/test_core.py::test_dry_run_shows_cache_hit PASSED
cli_anything/aws_cost/tests/test_core.py::test_error_mid_pagination_no_total_no_cache[exc0-False] PASSED
cli_anything/aws_cost/tests/test_core.py::test_error_mid_pagination_no_total_no_cache[exc1-False] PASSED
cli_anything/aws_cost/tests/test_core.py::test_error_mid_pagination_no_total_no_cache[exc2-True] PASSED
cli_anything/aws_cost/tests/test_core.py::test_error_mid_pagination_no_total_no_cache[exc3-True] PASSED
cli_anything/aws_cost/tests/test_core.py::test_no_credentials PASSED
cli_anything/aws_cost/tests/test_core.py::test_tag_key_changes_cache_key PASSED
cli_anything/aws_cost/tests/test_core.py::test_bad_config[cfg0] PASSED
cli_anything/aws_cost/tests/test_core.py::test_bad_config[cfg1] PASSED
cli_anything/aws_cost/tests/test_core.py::test_bad_config[cfg2] PASSED
cli_anything/aws_cost/tests/test_core.py::test_bad_config[cfg3] PASSED
cli_anything/aws_cost/tests/test_core.py::test_bad_config[cfg4] PASSED
cli_anything/aws_cost/tests/test_core.py::test_future_month_refused PASSED
cli_anything/aws_cost/tests/test_core.py::test_status_sends_no_ce_request PASSED
cli_anything/aws_cost/tests/test_core.py::test_audit_list PASSED
cli_anything/aws_cost/tests/test_core.py::test_non_object_config_is_value_error[null] PASSED
cli_anything/aws_cost/tests/test_core.py::test_non_object_config_is_value_error[[]] PASSED
cli_anything/aws_cost/tests/test_core.py::test_non_object_config_is_value_error[3] PASSED
cli_anything/aws_cost/tests/test_core.py::test_non_object_config_is_value_error["x"] PASSED
cli_anything/aws_cost/tests/test_core.py::test_cache_is_per_account PASSED
cli_anything/aws_cost/tests/test_core.py::test_bad_sts_account_refused_before_any_ce_call PASSED
cli_anything/aws_cost/tests/test_core.py::test_make_ce_has_no_automatic_retries PASSED
cli_anything/aws_cost/tests/test_core.py::test_pages_after_utc_midnight_counted_on_new_day PASSED
cli_anything/aws_cost/tests/test_core.py::test_cache_entry_with_other_account_inside_is_a_miss PASSED
cli_anything/aws_cost/tests/test_full_e2e.py::TestCLISubprocess::test_help_lists_groups PASSED
cli_anything/aws_cost/tests/test_full_e2e.py::TestCLISubprocess::test_missing_credentials_is_json_error PASSED
cli_anything/aws_cost/tests/test_full_e2e.py::TestCLISubprocess::test_bad_month_is_json_error PASSED
cli_anything/aws_cost/tests/test_full_e2e.py::TestCLISubprocess::test_dry_run_without_credentials_logs_nothing PASSED
cli_anything/aws_cost/tests/test_full_e2e.py::TestLive::test_status SKIPPED
cli_anything/aws_cost/tests/test_full_e2e.py::TestLive::test_spend_last_month_total_is_sum SKIPPED
cli_anything/aws_cost/tests/test_spendmodel.py::test_build_sums_per_item_and_project_and_total PASSED
cli_anything/aws_cost/tests/test_spendmodel.py::test_build_refuses_two_currencies PASSED
cli_anything/aws_cost/tests/test_spendmodel.py::test_build_empty_is_zero_not_error PASSED
cli_anything/aws_cost/tests/test_spendmodel.py::test_dec_refuses_non_numbers[None] PASSED
cli_anything/aws_cost/tests/test_spendmodel.py::test_dec_refuses_non_numbers[True] PASSED
cli_anything/aws_cost/tests/test_spendmodel.py::test_dec_refuses_non_numbers[1.5] PASSED
cli_anything/aws_cost/tests/test_spendmodel.py::test_dec_refuses_non_numbers[abc] PASSED
cli_anything/aws_cost/tests/test_spendmodel.py::test_dec_refuses_non_numbers[NaN] PASSED
cli_anything/aws_cost/tests/test_spendmodel.py::test_dec_refuses_non_numbers[Infinity] PASSED
cli_anything/aws_cost/tests/test_spendmodel.py::test_dec_refuses_non_numbers[bad6] PASSED
cli_anything/aws_cost/tests/test_spendmodel.py::test_dec_refuses_non_numbers[bad7] PASSED
cli_anything/aws_cost/tests/test_spendmodel.py::test_dec_accepts_int_str_decimal PASSED
cli_anything/aws_cost/tests/test_spendmodel.py::test_month_or_now PASSED
cli_anything/aws_cost/tests/test_spendmodel.py::test_bounds_and_settled PASSED
======================== 62 passed, 2 skipped in 0.5s =========================
```
