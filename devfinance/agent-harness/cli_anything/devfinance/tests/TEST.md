# TEST.md: cli-anything-devfinance

## Part 1: plan

| File | Count | Needs |
|---|---|---|
| `test_core.py` | 83 | nothing. Fake `run` callable, Click `CliRunner`, tmp home |
| `test_full_e2e.py` `TestCLISubprocess` | 4 | installed `cli-anything-devfinance`, no siblings on PATH |
| `test_full_e2e.py` `TestFakeSiblings` | 1 | nothing. Test writes fake sibling executables |
| `test_full_e2e.py` `TestLive` | 1 | real sibling CLIs + their keys + `CLI_ANYTHING_DEVFINANCE_LIVE=1` |

### Unit coverage

- `model`: round trip, bad kind, bad month, currency upper-cased, `project` round trip, old line without `project` loads, empty project refused.
- `money`: 2 dp rounding half up, minor units for 2, 0 and 3 decimal currencies, output keeps the currency's decimals (KWD 3, JPY 0), no exponent notation in str.
- `coverage`: records read from every snapshot version (v3 status dict, v2 list + errors, v1 lines + errors), `gaps()` flags partial, not_pulled and sources enabled after the snapshot, `collect()` turns bad sibling output into `failed` but lets a devfinance bug (NameError) raise.
- `ledger`: plan over every combination of in-snapshot × booked 0/1/2 × same/other amount × our tag: create only when not booked, update only a single booking with another amount, conflicts and orphans never written, no line dropped from the plan.
- `runner`: missing exe → pip line (+ PR number and README pointer for unmerged sources), `--json` passed + absolute path + timeout + no shell, JSON `error` used, stderr fallback, bad JSON, timeout, can't start (OSError) → `SourceError`.
- `sources`: every field each adapter reads, missing / null / wrong type → that source `failed` naming the field, others still `ok` (18 cases), Stripe MRR per product with `metadata.project`, Hetzner `project` label (item stays `server:<id>`), spend reader (`<item> @<project>`, estimate = not complete, wrong month / total ≠ sum / no `project` field / bad project / float amount / bad `complete` → failed), GitHub needs an account and passes `--org`, Hetzner per server + off-but-billed, Porkbun renewal / 12 + unknown price → partial, not $0 + 60-day window (auto-renew on only).
- `config`: defaults, load + upper-casing + Decimal, unknown source refused, fx rate 0 or negative refused, spend sources opt-in (default unchanged), `projects` map checked (id under two projects for one source, unknown source, `unassigned` as a name, non-list), same id under two sources allowed, `github` account shape.
- `reports`: `to_base` with and without rates, month report with fx, missing fx → null, burn over last N months, runway burning + profitable, empty burn, months with source errors left out of burn. One side missing fx keeps the other side's subtotal (month and burn), net stays null. Runway uses the unrounded net: a burn under a cent is still burning. Hetzner lines keyed by server id: a rename keeps the ledger description. Project resolution order (config map by item, by vendor value, map is per source, vendor value, `unassigned`), project report per-side FX, `unassigned` always present, projects sum to month report on every side.
- `snapshots`: per-source status saved, file name from UTC time, sorted load, latest per month wins.
- `devfinance_cli`: sources installed flags, pull keeps per-source errors, `--source` filter marks the other enabled sources not pulled, repeated source fetched once, month pulled before a source was enabled left out of burn + month incomplete, partial source keeps priced lines + month incomplete, all fail → exit 1 + no file, report before pull, report month, runway needs cash, runway burning, runway missing fx, burn, find unused with one source down, runway `incomplete` when a spend source failed, month `complete: false`, ledger (in-memory fake Firefly): dry run writes nothing + needs `--yes`, currency filter, account currency mismatch refused, partial snapshot refused then `--allow-partial`, `--yes` exact create args, re-run with the local log deleted → all unchanged, changed estimate → `transactions update` of that id, double booking + orphan listed and untouched, every list page read, duplicate counted + failure exit 1 + audit, unreadable list → error and no writes, Firefly not configured, ISK/UGX x100, audit list, pull with all four spend sources (one failing) then `report project` and `report month` agree. Billed month not final → partial, left out of burn; `pull --month` re-fetches billed sources only, keeps Stripe from that month, month then complete; `--month` current / bad / no snapshot / no billed source refused before any call; burn `estimate` false with only final billed lines, true with Stripe. Config that is not a JSON object → error.

### E2E scenarios

- **Offline subprocess.** Help lists groups. `sources` shows none installed. `report month` before pull → error. `pull` with no siblings → exit 1, install hint.
- **Fake siblings, real subprocess.** Solo dev with $500 MRR, two Hetzner boxes (one off), one domain. Test writes executables named like the real CLIs that print the same JSON shapes, puts them first on PATH. `sources` all installed → `pull` (4 lines) → `report month` (net 489.08 USD with EUR at 1.10) → `burn` → `runway` profitable → `find unused` (the off server) → `ledger sync --dry-run` (2, account EUR matches) → USD lines into the EUR account refused, nothing written → `--yes` (2 created, args checked in the fake Firefly log) → `--yes` again (reads Firefly: 2 unchanged, nothing sent) → audit = 2 creates.
- **Live, opt-in.** Real `pull` + `report month` against whatever siblings + keys are set up.

## Part 2: results

macOS, Python 3.12, installed command (`CLI_ANYTHING_FORCE_INSTALLED=1`), no keys.

```
cli_anything/devfinance/tests/test_core.py::test_line_roundtrip PASSED
cli_anything/devfinance/tests/test_core.py::test_line_validates PASSED
cli_anything/devfinance/tests/test_core.py::test_fmt_two_decimals PASSED
cli_anything/devfinance/tests/test_core.py::test_fmt_uses_currency_decimals PASSED
cli_anything/devfinance/tests/test_core.py::test_month_report_keeps_three_decimals PASSED
cli_anything/devfinance/tests/test_core.py::test_minor_to_decimal PASSED
cli_anything/devfinance/tests/test_core.py::test_run_cli_missing_exe PASSED
cli_anything/devfinance/tests/test_core.py::test_run_cli_parses_json_and_passes_json_flag PASSED
cli_anything/devfinance/tests/test_core.py::test_run_cli_error_uses_json_error PASSED
cli_anything/devfinance/tests/test_core.py::test_run_cli_error_falls_back_to_stderr PASSED
cli_anything/devfinance/tests/test_core.py::test_run_cli_bad_json PASSED
cli_anything/devfinance/tests/test_core.py::test_run_cli_timeout PASSED
cli_anything/devfinance/tests/test_core.py::test_registry PASSED
cli_anything/devfinance/tests/test_core.py::test_stripe_fetch PASSED
cli_anything/devfinance/tests/test_core.py::test_hetzner_fetch_and_unused PASSED
cli_anything/devfinance/tests/test_core.py::test_porkbun_fetch_amortizes PASSED
cli_anything/devfinance/tests/test_core.py::test_porkbun_fetch_unknown_price_is_partial_not_zero PASSED
cli_anything/devfinance/tests/test_core.py::test_porkbun_unused_window PASSED
cli_anything/devfinance/tests/test_core.py::test_config_defaults_and_load PASSED
cli_anything/devfinance/tests/test_core.py::test_config_rejects_unknown_source PASSED
cli_anything/devfinance/tests/test_core.py::test_to_base PASSED
cli_anything/devfinance/tests/test_core.py::test_month_report_with_fx PASSED
cli_anything/devfinance/tests/test_core.py::test_month_report_missing_fx PASSED
cli_anything/devfinance/tests/test_core.py::test_burn_and_runway PASSED
cli_anything/devfinance/tests/test_core.py::test_burn_missing_fx_and_empty PASSED
cli_anything/devfinance/tests/test_core.py::test_coverage_records_every_snapshot_version PASSED
cli_anything/devfinance/tests/test_core.py::test_gaps_is_the_one_completeness_rule PASSED
cli_anything/devfinance/tests/test_core.py::test_collect_boundary PASSED
cli_anything/devfinance/tests/test_core.py::test_run_cli_launch_failure_is_source_error PASSED
cli_anything/devfinance/tests/test_core.py::test_snapshots_roundtrip PASSED
cli_anything/devfinance/tests/test_core.py::test_sources PASSED
cli_anything/devfinance/tests/test_core.py::test_pull_stripe_live_passes_live_flag PASSED
cli_anything/devfinance/tests/test_core.py::test_stripe_live_must_be_bool[yes] PASSED
cli_anything/devfinance/tests/test_core.py::test_stripe_live_must_be_bool[1] PASSED
cli_anything/devfinance/tests/test_core.py::test_stripe_live_must_be_bool[None] PASSED
cli_anything/devfinance/tests/test_core.py::test_pull_saves_snapshot_and_keeps_errors PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[stripe-by_product-missing] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[stripe-by_product-null] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[stripe-by_product-wrong_type] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[hetzner-currency-missing] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[hetzner-currency-null] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[hetzner-currency-wrong_type] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[hetzner-servers-missing] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[hetzner-servers-null] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[hetzner-servers-wrong_type] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[hetzner-off_but_billed-missing] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[hetzner-off_but_billed-null] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[hetzner-off_but_billed-wrong_type] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[porkbun-domains-missing] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[porkbun-domains-null] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[porkbun-domains-wrong_type] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[porkbun-unknown_tld-missing] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[porkbun-unknown_tld-null] PASSED
cli_anything/devfinance/tests/test_core.py::test_sibling_reply_missing_field_fails_source_not_zero[porkbun-unknown_tld-wrong_type] PASSED
cli_anything/devfinance/tests/test_core.py::test_pull_partial_source_keeps_lines_and_marks_incomplete PASSED
cli_anything/devfinance/tests/test_core.py::test_pull_only_selected_source PASSED
cli_anything/devfinance/tests/test_core.py::test_month_pulled_before_source_enabled_left_out_of_burn PASSED
cli_anything/devfinance/tests/test_core.py::test_pull_repeated_source_fetched_once PASSED
cli_anything/devfinance/tests/test_core.py::test_pull_all_fail PASSED
cli_anything/devfinance/tests/test_core.py::test_report_month_needs_pull PASSED
cli_anything/devfinance/tests/test_core.py::test_report_month PASSED
cli_anything/devfinance/tests/test_core.py::test_report_runway_needs_cash PASSED
cli_anything/devfinance/tests/test_core.py::test_report_runway_burning PASSED
cli_anything/devfinance/tests/test_core.py::test_report_runway_missing_fx PASSED
cli_anything/devfinance/tests/test_core.py::test_report_burn PASSED
cli_anything/devfinance/tests/test_core.py::test_find_unused PASSED
cli_anything/devfinance/tests/test_core.py::test_ledger_sync_dry_run_is_read_only_and_needs_yes PASSED
cli_anything/devfinance/tests/test_core.py::test_ledger_sync_currency_filter PASSED
cli_anything/devfinance/tests/test_core.py::test_ledger_sync_refuses_account_currency_mismatch PASSED
cli_anything/devfinance/tests/test_core.py::test_ledger_sync_refuses_partial_snapshot PASSED
cli_anything/devfinance/tests/test_core.py::test_ledger_sync_creates_then_rerun_is_unchanged_without_local_log PASSED
cli_anything/devfinance/tests/test_core.py::test_ledger_sync_updates_changed_estimate PASSED
cli_anything/devfinance/tests/test_core.py::test_ledger_sync_conflict_and_orphan_left_alone PASSED
cli_anything/devfinance/tests/test_core.py::test_ledger_sync_reads_every_page PASSED
cli_anything/devfinance/tests/test_core.py::test_ledger_sync_duplicate_counted_failure_exit_1 PASSED
cli_anything/devfinance/tests/test_core.py::test_ledger_sync_unreadable_firefly_list_writes_nothing PASSED
cli_anything/devfinance/tests/test_core.py::test_ledger_sync_firefly_not_configured PASSED
cli_anything/devfinance/tests/test_core.py::test_burn_skips_months_with_source_errors PASSED
cli_anything/devfinance/tests/test_core.py::test_report_runway_incomplete PASSED
cli_anything/devfinance/tests/test_core.py::test_minor_to_decimal_isk_ugx PASSED
cli_anything/devfinance/tests/test_core.py::test_audit_list PASSED
cli_anything/devfinance/tests/test_core.py::test_ledger_plan_every_combination PASSED
cli_anything/devfinance/tests/test_core.py::test_hetzner_rename_keeps_ledger_key PASSED
cli_anything/devfinance/tests/test_core.py::test_config_rejects_non_positive_fx[0] PASSED
cli_anything/devfinance/tests/test_core.py::test_config_rejects_non_positive_fx[-1.08] PASSED
cli_anything/devfinance/tests/test_core.py::test_runway_uses_unrounded_net PASSED
cli_anything/devfinance/tests/test_core.py::test_one_side_missing_fx_keeps_the_other_subtotal PASSED
cli_anything/devfinance/tests/test_core.py::test_old_snapshot_line_without_project_loads PASSED
cli_anything/devfinance/tests/test_core.py::test_config_projects_and_github PASSED
cli_anything/devfinance/tests/test_core.py::test_config_projects_refused[cfg0-under both] PASSED
cli_anything/devfinance/tests/test_core.py::test_config_projects_refused[cfg1-unknown source] PASSED
cli_anything/devfinance/tests/test_core.py::test_config_projects_refused[cfg2-not allowed] PASSED
cli_anything/devfinance/tests/test_core.py::test_config_projects_refused[cfg3-list] PASSED
cli_anything/devfinance/tests/test_core.py::test_config_projects_refused[cfg4-object] PASSED
cli_anything/devfinance/tests/test_core.py::test_config_projects_refused[cfg5-github] PASSED
cli_anything/devfinance/tests/test_core.py::test_config_projects_refused[cfg6-github] PASSED
cli_anything/devfinance/tests/test_core.py::test_same_id_under_two_sources_is_fine PASSED
cli_anything/devfinance/tests/test_core.py::test_default_sources_stay_opt_in PASSED
cli_anything/devfinance/tests/test_core.py::test_resolve_order PASSED
cli_anything/devfinance/tests/test_core.py::test_spend_fetch PASSED
cli_anything/devfinance/tests/test_core.py::test_spend_fetch_unfinished_month_is_partial_with_lines PASSED
cli_anything/devfinance/tests/test_core.py::test_spend_fetch_broken_reply_raises[change0] PASSED
cli_anything/devfinance/tests/test_core.py::test_spend_fetch_broken_reply_raises[change1] PASSED
cli_anything/devfinance/tests/test_core.py::test_spend_fetch_broken_reply_raises[change2] PASSED
cli_anything/devfinance/tests/test_core.py::test_spend_fetch_broken_reply_raises[change3] PASSED
cli_anything/devfinance/tests/test_core.py::test_spend_fetch_broken_reply_raises[change4] PASSED
cli_anything/devfinance/tests/test_core.py::test_spend_fetch_broken_reply_raises[change5] PASSED
cli_anything/devfinance/tests/test_core.py::test_spend_fetch_broken_reply_raises[change6] PASSED
cli_anything/devfinance/tests/test_core.py::test_github_needs_account_and_passes_it PASSED
cli_anything/devfinance/tests/test_core.py::test_hetzner_label_is_project PASSED
cli_anything/devfinance/tests/test_core.py::test_project_report_sums_to_month_report_and_per_side_fx PASSED
cli_anything/devfinance/tests/test_core.py::test_cli_pull_new_sources_and_report_project PASSED
cli_anything/devfinance/tests/test_core.py::test_project_report_unassigned_always_present PASSED
cli_anything/devfinance/tests/test_core.py::test_non_object_config_is_value_error[null] PASSED
cli_anything/devfinance/tests/test_core.py::test_non_object_config_is_value_error[[]] PASSED
cli_anything/devfinance/tests/test_core.py::test_non_object_config_is_value_error[3] PASSED
cli_anything/devfinance/tests/test_core.py::test_non_object_config_is_value_error["x"] PASSED
cli_anything/devfinance/tests/test_core.py::test_unfinished_billed_month_left_out_of_burn_until_settled PASSED
cli_anything/devfinance/tests/test_core.py::test_pull_month_refused[args0-only a past month] PASSED
cli_anything/devfinance/tests/test_core.py::test_pull_month_refused[args1-YYYY-MM] PASSED
cli_anything/devfinance/tests/test_core.py::test_pull_month_refused[args2-No snapshot for 2026-10] PASSED
cli_anything/devfinance/tests/test_core.py::test_pull_month_refused[args3-No billed source] PASSED
cli_anything/devfinance/tests/test_core.py::test_burn_estimate_false_when_only_billed_final_lines PASSED
cli_anything/devfinance/tests/test_full_e2e.py::TestCLISubprocess::test_help PASSED
cli_anything/devfinance/tests/test_full_e2e.py::TestCLISubprocess::test_sources_none_installed PASSED
cli_anything/devfinance/tests/test_full_e2e.py::TestCLISubprocess::test_report_without_snapshot PASSED
cli_anything/devfinance/tests/test_full_e2e.py::TestCLISubprocess::test_pull_with_no_siblings PASSED
cli_anything/devfinance/tests/test_full_e2e.py::TestFakeSiblings::test_full_flow PASSED
cli_anything/devfinance/tests/test_full_e2e.py::TestLive::test_pull_and_month SKIPPED
======================== 128 passed, 1 skipped in 0.5s ========================
```

Live run needs real keys. Not run here.
