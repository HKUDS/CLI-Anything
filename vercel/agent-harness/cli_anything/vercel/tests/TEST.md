# Tests: cli-anything-vercel

## Part 1: plan

### Unit (`test_core.py`, `test_spendmodel.py`)

Fake HTTP session. No token, no network.

- `core/spendmodel.py`: sum per (item, project), exact total, two currencies refused, empty month = 0, `dec` refuses None / bool / float / NaN / text, month parse, bounds, 3-day settle.
- `core/client.py`: LA month bounds across DST (07:00 / 08:00 UTC), request params and bearer, JSONL parsed as Decimal (0.1 + 0.2 = 0.3), blank lines skipped, bad line or non-object → error, project only from a `Tags` object (string `"[object Object]"` → null, empty name → null), charge without `BilledCost` / `SkuId` / valid date or outside the LA month → error, 503 `billing_data_unavailable` retryable with `Retry-After`, 429 and 5xx retryable, 403 not, network error never shows the token, team id check, `setup.py` declares `tzdata` (no system time zone database on Windows).
- CLI: month (lines merged, credit nets out, `period_tz`), default month = LA month (Dec 1 05:00 UTC → November), other currency refused, bad / future month refused before any call, missing token, status window.

Checked by breaking rules on purpose (date window off, project parsed from a string, retryable off, UTC month instead of LA, bad JSONL line skipped): each fails tests.

### E2E (`test_full_e2e.py`)

- Subprocess, no token: `--help`, missing token → JSON error, bad month → JSON error.
- Live (needs `VERCEL_TOKEN`, optional `VERCEL_TEAM_ID`): status, last month total = sum of lines, (item, project) unique.

## Part 2: results

```
cli_anything/vercel/tests/test_core.py::test_la_bounds_follow_dst PASSED
cli_anything/vercel/tests/test_core.py::test_request_shape PASSED
cli_anything/vercel/tests/test_core.py::test_jsonl_parsed_as_decimal PASSED
cli_anything/vercel/tests/test_core.py::test_bad_jsonl_is_an_error[{"BilledCost": 1}\nnot json\n] PASSED
cli_anything/vercel/tests/test_core.py::test_bad_jsonl_is_an_error[[1, 2]\n] PASSED
cli_anything/vercel/tests/test_core.py::test_rows_project_from_tags_object_only PASSED
cli_anything/vercel/tests/test_core.py::test_bad_charge_is_an_error[bad0] PASSED
cli_anything/vercel/tests/test_core.py::test_bad_charge_is_an_error[bad1] PASSED
cli_anything/vercel/tests/test_core.py::test_bad_charge_is_an_error[bad2] PASSED
cli_anything/vercel/tests/test_core.py::test_bad_charge_is_an_error[bad3] PASSED
cli_anything/vercel/tests/test_core.py::test_bad_charge_is_an_error[bad4] PASSED
cli_anything/vercel/tests/test_core.py::test_bad_charge_is_an_error[bad5] PASSED
cli_anything/vercel/tests/test_core.py::test_http_errors[503-{"error": {"code": "billing_data_unavailable", "message": "later"}}-True] PASSED
cli_anything/vercel/tests/test_core.py::test_http_errors[429-{"error": {"code": "rate_limited"}}-True] PASSED
cli_anything/vercel/tests/test_core.py::test_http_errors[403-{"error": {"code": "forbidden", "message": "no"}}-False] PASSED
cli_anything/vercel/tests/test_core.py::test_http_errors[500-<html>-True] PASSED
cli_anything/vercel/tests/test_core.py::test_network_error_never_shows_token PASSED
cli_anything/vercel/tests/test_core.py::test_team_id_check PASSED
cli_anything/vercel/tests/test_core.py::test_spend_month PASSED
cli_anything/vercel/tests/test_core.py::test_default_month_is_la_month PASSED
cli_anything/vercel/tests/test_core.py::test_utc_month_before_la_month_starts_is_empty_not_error PASSED
cli_anything/vercel/tests/test_core.py::test_other_currency_refused PASSED
cli_anything/vercel/tests/test_core.py::test_bad_month_and_future PASSED
cli_anything/vercel/tests/test_core.py::test_missing_token PASSED
cli_anything/vercel/tests/test_core.py::test_status PASSED
cli_anything/vercel/tests/test_core.py::test_setup_declares_tzdata PASSED
cli_anything/vercel/tests/test_full_e2e.py::TestCLISubprocess::test_help_lists_groups PASSED
cli_anything/vercel/tests/test_full_e2e.py::TestCLISubprocess::test_missing_credentials_is_json_error PASSED
cli_anything/vercel/tests/test_full_e2e.py::TestCLISubprocess::test_bad_month_is_json_error PASSED
cli_anything/vercel/tests/test_full_e2e.py::TestLive::test_status SKIPPED
cli_anything/vercel/tests/test_full_e2e.py::TestLive::test_spend_last_month_total_is_sum SKIPPED
cli_anything/vercel/tests/test_spendmodel.py::test_build_sums_per_item_and_project_and_total PASSED
cli_anything/vercel/tests/test_spendmodel.py::test_build_refuses_two_currencies PASSED
cli_anything/vercel/tests/test_spendmodel.py::test_build_empty_is_zero_not_error PASSED
cli_anything/vercel/tests/test_spendmodel.py::test_dec_refuses_non_numbers[None] PASSED
cli_anything/vercel/tests/test_spendmodel.py::test_dec_refuses_non_numbers[True] PASSED
cli_anything/vercel/tests/test_spendmodel.py::test_dec_refuses_non_numbers[1.5] PASSED
cli_anything/vercel/tests/test_spendmodel.py::test_dec_refuses_non_numbers[abc] PASSED
cli_anything/vercel/tests/test_spendmodel.py::test_dec_refuses_non_numbers[NaN] PASSED
cli_anything/vercel/tests/test_spendmodel.py::test_dec_refuses_non_numbers[Infinity] PASSED
cli_anything/vercel/tests/test_spendmodel.py::test_dec_refuses_non_numbers[bad6] PASSED
cli_anything/vercel/tests/test_spendmodel.py::test_dec_refuses_non_numbers[bad7] PASSED
cli_anything/vercel/tests/test_spendmodel.py::test_dec_accepts_int_str_decimal PASSED
cli_anything/vercel/tests/test_spendmodel.py::test_month_or_now PASSED
cli_anything/vercel/tests/test_spendmodel.py::test_bounds_and_settled PASSED
======================== 43 passed, 2 skipped in 0.5s =========================
```
