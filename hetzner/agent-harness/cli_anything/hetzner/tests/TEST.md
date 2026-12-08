# TEST.md: cli-anything-hetzner

## Part 1: plan

| File | Count | Needs |
|---|---|---|
| `test_core.py` | 80 | nothing. Fake HTTP session, route-based fake client, Click `CliRunner` |
| `test_full_e2e.py` `TestCLISubprocess` | 3 | installed `cli-anything-hetzner` |
| `test_full_e2e.py` `TestReadOnly` | 4 | `HCLOUD_TOKEN`. Read-only real API |
| `test_full_e2e.py` `TestSpend` | 1 | `HCLOUD_TOKEN` + `CLI_ANYTHING_HETZNER_E2E_SPEND=1`, not Windows (no `--ssh-key`). Real server, about 0.01 EUR |

### Unit coverage

- `client`: auth header, GET params vs POST json, empty body (204 only; a 2xx without JSON is `bad_response`), error code/status/details, non-JSON error, network error, `next_page` paging, token env. List pages without the list, or a full page without pagination, are refused (a short page without pagination is complete).
- `pricing`: fleet type without a price for its location uses the `/server_types` catalog (fetched only then), priced nowhere → error, 2/4 dp formatting, per-location price, missing location lists alternatives, fleet totals gross + net, per-server rows.
- `guard`: budget load (Infinity, NaN, negative, junk refused), create refused without budget, per-server cap, `--max-monthly`, fleet overflow, audit log, secret file 0600 in 0700 dir (existing file tightened before the write, symlink refused), password create refused on Windows (no per-user ACL), path traversal in name refused.
- `hetzner_cli`: root password saved even when the success audit row can't be written, root password saved when the reply has no server id, `--max-monthly` NaN / Infinity / 0 refused, delete accepted but audit unwritable reports the server id, audit unwritable before send is a JSON error with nothing sent, an unknown outcome is still reported when its audit row can't be written, a timed-out delete says to check `server list`, a password create whose reply has no password is an error with the server id, a confirmed delete goes ahead when `/pricing` fails (dry run doesn't), hourly quote includes the primary IPv4, every write logs pending + outcome (failed on 409, unknown on network / 5xx / bad reply / no server id, with a "check server list" hint), fleet read + budget + POST under one lock, /pricing without currency refused, missing token, create without budget, dry run (price, fleet before/after, body with ssh keys + labels, type lookup by name), dry run without budget shows `blocked_by` and exits 0, needs `--yes`, fleet budget overflow, `--max-monthly`, unknown type, deprecated type, bad label, success (password to file, not stdout, not audit), uniqueness error hint + audit, delete by name dry run, delete needs `--yes` then deletes, unknown name, server-type list sorted + deprecated/location filters, server list label selector, report cost (budget left, off but billed, labels per row), status, location/image/ssh-key lists, audit list.

### E2E scenarios

- **Offline subprocess.** Help lists groups. Missing token JSON error. Bad label fails before network.
- **Read-only, real API.** status (currency), x86 types sorted by price (prints cheapest), locations, Ubuntu image exists, report cost.
- **Spend, real API, opt-in.** Simulates a solo dev launching a box. Cheapest x86 type + newest Ubuntu → temp budget sized to fit → dry run allowed → create `--yes` (price matches quote, root password file 0600) → list by label → delete in `finally` → audit = create, delete.

## Part 2: results

macOS, Python 3.12, installed command (`CLI_ANYTHING_FORCE_INSTALLED=1`), no token.

```
cli_anything/hetzner/tests/test_core.py::test_get_sends_auth_and_params PASSED
cli_anything/hetzner/tests/test_core.py::test_post_sends_json PASSED
cli_anything/hetzner/tests/test_core.py::test_empty_body_ok PASSED
cli_anything/hetzner/tests/test_core.py::test_2xx_without_json_is_an_error_not_empty PASSED
cli_anything/hetzner/tests/test_core.py::test_error_mapping PASSED
cli_anything/hetzner/tests/test_core.py::test_error_without_json PASSED
cli_anything/hetzner/tests/test_core.py::test_network_error PASSED
cli_anything/hetzner/tests/test_core.py::test_list_all_follows_next_page PASSED
cli_anything/hetzner/tests/test_core.py::test_list_all_refuses_incomplete_pages[body0] PASSED
cli_anything/hetzner/tests/test_core.py::test_list_all_refuses_incomplete_pages[body1] PASSED
cli_anything/hetzner/tests/test_core.py::test_list_all_refuses_incomplete_pages[body2] PASSED
cli_anything/hetzner/tests/test_core.py::test_list_all_short_page_without_paging_is_complete PASSED
cli_anything/hetzner/tests/test_core.py::test_get_token PASSED
cli_anything/hetzner/tests/test_core.py::test_fmt PASSED
cli_anything/hetzner/tests/test_core.py::test_type_price PASSED
cli_anything/hetzner/tests/test_core.py::test_type_price_missing_location PASSED
cli_anything/hetzner/tests/test_core.py::test_fleet_cost PASSED
cli_anything/hetzner/tests/test_core.py::test_fleet_cost_server_without_ipv4 PASSED
cli_anything/hetzner/tests/test_core.py::test_ipv4_price_missing_location_refuses PASSED
cli_anything/hetzner/tests/test_core.py::test_budget_load PASSED
cli_anything/hetzner/tests/test_core.py::test_budget_load_rejects_non_finite_or_negative["Infinity"] PASSED
cli_anything/hetzner/tests/test_core.py::test_budget_load_rejects_non_finite_or_negative["-Infinity"] PASSED
cli_anything/hetzner/tests/test_core.py::test_budget_load_rejects_non_finite_or_negative["NaN"] PASSED
cli_anything/hetzner/tests/test_core.py::test_budget_load_rejects_non_finite_or_negative["-5"] PASSED
cli_anything/hetzner/tests/test_core.py::test_budget_load_rejects_non_finite_or_negative["abc"] PASSED
cli_anything/hetzner/tests/test_core.py::test_check_create_requires_budget PASSED
cli_anything/hetzner/tests/test_core.py::test_check_create_limits PASSED
cli_anything/hetzner/tests/test_core.py::test_audit_log PASSED
cli_anything/hetzner/tests/test_core.py::test_save_secret PASSED
cli_anything/hetzner/tests/test_core.py::test_missing_token PASSED
cli_anything/hetzner/tests/test_core.py::test_create_without_budget_refused PASSED
cli_anything/hetzner/tests/test_core.py::test_create_dry_run PASSED
cli_anything/hetzner/tests/test_core.py::test_create_needs_yes PASSED
cli_anything/hetzner/tests/test_core.py::test_create_over_fleet_budget PASSED
cli_anything/hetzner/tests/test_core.py::test_create_max_monthly_flag PASSED
cli_anything/hetzner/tests/test_core.py::test_create_unknown_type PASSED
cli_anything/hetzner/tests/test_core.py::test_create_deprecated_type PASSED
cli_anything/hetzner/tests/test_core.py::test_create_bad_label PASSED
cli_anything/hetzner/tests/test_core.py::test_create_success_saves_password_not_stdout PASSED
cli_anything/hetzner/tests/test_core.py::test_password_saved_even_if_audit_append_fails PASSED
cli_anything/hetzner/tests/test_core.py::test_fleet_type_without_location_price_uses_catalog PASSED
cli_anything/hetzner/tests/test_core.py::test_fleet_with_embedded_prices_skips_catalog PASSED
cli_anything/hetzner/tests/test_core.py::test_fleet_type_priced_nowhere_is_an_error PASSED
cli_anything/hetzner/tests/test_core.py::test_create_uniqueness_error_hint PASSED
cli_anything/hetzner/tests/test_core.py::test_create_unknown_outcome_logged_and_explained[err0] PASSED
cli_anything/hetzner/tests/test_core.py::test_create_unknown_outcome_logged_and_explained[err1] PASSED
cli_anything/hetzner/tests/test_core.py::test_create_unknown_outcome_logged_and_explained[err2] PASSED
cli_anything/hetzner/tests/test_core.py::test_create_reply_without_server_id_is_unknown PASSED
cli_anything/hetzner/tests/test_core.py::test_pricing_without_currency_refused PASSED
cli_anything/hetzner/tests/test_core.py::test_create_reads_fleet_and_posts_under_lock PASSED
cli_anything/hetzner/tests/test_core.py::test_delete_by_name_dry_run PASSED
cli_anything/hetzner/tests/test_core.py::test_delete_needs_yes_then_deletes PASSED
cli_anything/hetzner/tests/test_core.py::test_delete_unknown_name PASSED
cli_anything/hetzner/tests/test_core.py::test_server_type_list_sorted_and_filters PASSED
cli_anything/hetzner/tests/test_core.py::test_server_list_and_label_selector PASSED
cli_anything/hetzner/tests/test_core.py::test_report_cost PASSED
cli_anything/hetzner/tests/test_core.py::test_report_cost_rows_carry_labels PASSED
cli_anything/hetzner/tests/test_core.py::test_status PASSED
cli_anything/hetzner/tests/test_core.py::test_simple_lists PASSED
cli_anything/hetzner/tests/test_core.py::test_audit_list PASSED
cli_anything/hetzner/tests/test_core.py::test_create_dry_run_without_budget_shows_block PASSED
cli_anything/hetzner/tests/test_core.py::test_create_dry_run_allowed_flag PASSED
cli_anything/hetzner/tests/test_core.py::test_delete_numeric_name_that_is_another_id_refused PASSED
cli_anything/hetzner/tests/test_core.py::test_delete_numeric_name_without_id_clash_uses_name PASSED
cli_anything/hetzner/tests/test_core.py::test_delete_by_id_flag_is_exact PASSED
cli_anything/hetzner/tests/test_core.py::test_create_without_ssh_key_refused_if_password_cant_be_saved PASSED
cli_anything/hetzner/tests/test_core.py::test_create_with_ssh_key_skips_password_preflight PASSED
cli_anything/hetzner/tests/test_core.py::test_delete_ok_but_audit_unwritable_reports_the_delete PASSED
cli_anything/hetzner/tests/test_core.py::test_audit_unwritable_before_send_is_json_error PASSED
cli_anything/hetzner/tests/test_core.py::test_password_create_refused_on_windows PASSED
cli_anything/hetzner/tests/test_core.py::test_unknown_outcome_survives_unwritable_audit PASSED
cli_anything/hetzner/tests/test_core.py::test_unknown_delete_says_check_server_list PASSED
cli_anything/hetzner/tests/test_core.py::test_password_create_without_password_in_reply_is_an_error PASSED
cli_anything/hetzner/tests/test_core.py::test_delete_goes_ahead_when_pricing_fails PASSED
cli_anything/hetzner/tests/test_core.py::test_password_kept_when_reply_has_no_server_id PASSED
cli_anything/hetzner/tests/test_core.py::test_save_secret_refuses_symlink PASSED
cli_anything/hetzner/tests/test_core.py::test_save_secret_tightens_existing_file_before_writing PASSED
cli_anything/hetzner/tests/test_core.py::test_max_monthly_flag_rejects_non_finite[NaN] PASSED
cli_anything/hetzner/tests/test_core.py::test_max_monthly_flag_rejects_non_finite[Infinity] PASSED
cli_anything/hetzner/tests/test_core.py::test_max_monthly_flag_rejects_non_finite[-1] PASSED
cli_anything/hetzner/tests/test_core.py::test_max_monthly_flag_rejects_non_finite[0] PASSED
cli_anything/hetzner/tests/test_core.py::test_non_object_config_and_audit_are_value_errors[null] PASSED
cli_anything/hetzner/tests/test_core.py::test_non_object_config_and_audit_are_value_errors[[]] PASSED
cli_anything/hetzner/tests/test_core.py::test_non_object_config_and_audit_are_value_errors[3] PASSED
cli_anything/hetzner/tests/test_core.py::test_non_object_config_and_audit_are_value_errors["x"] PASSED
cli_anything/hetzner/tests/test_full_e2e.py::TestCLISubprocess::test_help PASSED
cli_anything/hetzner/tests/test_full_e2e.py::TestCLISubprocess::test_missing_token PASSED
cli_anything/hetzner/tests/test_full_e2e.py::TestCLISubprocess::test_bad_label_before_network PASSED
cli_anything/hetzner/tests/test_full_e2e.py::TestReadOnly::test_status SKIPPED
cli_anything/hetzner/tests/test_full_e2e.py::TestReadOnly::test_server_types_sorted SKIPPED
cli_anything/hetzner/tests/test_full_e2e.py::TestReadOnly::test_catalog SKIPPED
cli_anything/hetzner/tests/test_full_e2e.py::TestReadOnly::test_report_cost SKIPPED
cli_anything/hetzner/tests/test_full_e2e.py::TestSpend::test_create_list_delete SKIPPED
======================== 88 passed, 5 skipped in 0.5s =========================
```

Real API runs: commands in [README](../README.md#tests). Results go here once run.
