# Verilator CLI Harness - Test Documentation

## Test Inventory

| File | Test Classes | Test Count | Focus |
|------|-------------|------------|-------|
| `test_core.py` | 7 | 49 | Unit tests for project lifecycle, waivers, filelist, diagnostics parser, VCD waveform queries and parser edge cases, simulation execution integrity, AST pin/case/dtype tracing, CLI JSON error handling, coverage.dat fields, GTKWave savefile |
| `test_core.py` | 7 | 53 | Unit tests for project lifecycle, waivers, filelist, diagnostics parser, VCD waveform queries and parser edge cases, simulation execution integrity, AST pin/case/dtype tracing, CLI JSON error handling, coverage.dat fields, GTKWave savefile |
| `test_full_e2e.py` | 2 | 15 | E2E workflows: real Verilator 5.x FIFO simulation, VCD queries, coverage merge/annotate, `--stats`, elaborated AST (`--json-only`) port/driver/load analysis (typedef/enum/struct, instances, timing, guards, system tasks), TB generation (packed/unpacked arrays, native integral and real ports, string parameters), assertion-failure detection, `.vlt` waiver generation/regeneration, CLI subprocess and streaming JSON REPL |
| **Total** | **9** | **64** | |
| **Total** | **9** | **68** | |

## Unit Tests (`test_core.py`)

All unit tests use synthetic in-memory data (`SAMPLE_VCD`, `SAMPLE_COV_DAT`) or fake executables. No Verilator binary is required.

### TestSessionAndProject (5 tests)
- Create, save, and reopen a Verilator project JSON
- Manage RTL sources, `+define+`, `-G` parameters, and 50-step `session undo / redo`
- Generate standard EDA `.f` filelists (`+incdir+`, `+define+`, waivers, sources)
- Create and attach `.vlt` waiver rules (`lint_off -rule ...`)
- Changing the project top re-scopes `-G` parameter overrides (cleared for the new top, restored by undo)

### TestDiagnosticsParser (1 test)
- Parse `%Warning-<CODE>` and `%Error` lines into structured `{severity, code, file, line, column, message}` objects

### TestWaveformEngine (32 tests)
### TestWaveformEngine (35 tests)
- Extract VCD scope hierarchy, timescale, and wildcard-filtered signal metadata (`wave hier`)
- Query time-windowed signal slices with state reconstruction and hex/bin/dec radix formatting (`wave slice`)
- Search timestamps satisfying multi-signal boolean conditions (`wave find`)
- Detect signals in `X` or `Z` state at a specific timestamp (`wave check-x`)
- Clean UVM runs with zero-count report summaries are not flagged as failures; recorded failed builds block `sim run`
- Nonzero UVM report-catcher statistics (demoted/caught reports) are not failures; genuine severity records are still detected
- UVM severity matches at record headers only — UVM_INFO messages mentioning UVM_ERROR/UVM_FATAL do not fail passing runs
- Parse compact VCD bodies: multiple records per line (`x! 1"`), multiple timestamps per line (`#0 0! #10 1!`), values inside one-line `$dumpvars ... $end`, inline `$comment ... $end` blocks, wrapped vector records with single- or multi-character id codes, and records following a multiline comment terminator
- Records after `$enddefinitions` and after plain `$end` directives on the same line are tokenized, not dropped; header declarations (`$var`, `$scope`, `$timescale`) may wrap physical lines, and several header commands may share a line
- A leading `$comment` chunk (after a wrapped id or a header `$end`) never parses its body as records or timestamps; a `$enddefinitions` without `$end` does not absorb the body
- A leading `$comment` chunk (after a wrapped id or a header `$end`) never parses its body as records or timestamps; a `$enddefinitions` without `$end` does not absorb the body and keeps same-line records
- Packed header lines that include `$date`/`$version`/`$comment` parse fully, ancestor scopes that hold only sub-scopes survive, and a vector id code resolves after an intervening directive or comment (including `$`/`b`-leading id codes)
- `wave hier --pattern` matches literal array-element names (`arr[0]`), scope filters do not leak sibling scopes sharing a string prefix, signal-less scopes remain discoverable, and scopes filtered out by `--pattern` are not resurrected
- Inverted windows, empty signal lists, and `max_matches=0` return no samples/matches
- Execute the recorded successful-build binary after reopening a project from another working directory; reject overwritten binaries via mtime check
- Compile-input changes mark the recorded build stale and block `sim run` until rebuild — including when no build record exists — and undo restores runnability
- Collector compile options (coverage enable/mode, trace enable/format/depth) invalidate the build; artifact filename changes do not
- Trace/coverage config commands preserve options that were not passed (no silent resets of format, filename, depth, mode, or `.dat` path)
- Attaching a `.vlt` waiver invalidates the recorded build; re-attaching an already attached file does not
- `open_project` fills missing keys from defaults so partial project JSON cannot produce opaque `KeyError`s
- Undo invalidates restored `last_sim` artifact references whose files were replaced by later runs; automatic VCD/coverage path resolution and GTKWave export refuse invalidated artifacts instead of falling back to the replaced files (explicit overrides still work)
- Reopening a saved project validates artifact mtimes and rejects measurements overwritten by another project's run in a shared directory
- Live-session automatic resolution and GTKWave export revalidate artifact timestamps without reopen/undo
- Trace-config renames reconcile default, custom, and nested-directory `$dumpfile` outputs via pre-run freshness snapshots; stale traces are purged, never published
- Pre-run artifact cleanup failures abort the run instead of publishing the previous run's files as current results
- When the latest run produced no artifact, automatic resolution/export refuses configured-path fallback to older files (explicit overrides still work)

### TestAstTracing (5 tests)
### TestAstTracing (6 tests)
- Bidirectional (`RW`) cell pin references count as both drivers and loads; `RD`/`WR` stay exclusive (synthetic AST, no backend)
- One-hot `case (1'b1)` item conditions (`state[0]`, `state[1]`) count as `case_item` loads of the selector bus
- Packed struct dtypes resolve member widths when member dtypes are available
- Unpacked composite ports are rejected by scaffolding instead of emitting a one-bit scalar
- Packed arrays of structs propagate unknown element widths instead of crashing

### TestCliJsonOutput (1 test)
- Auto-save persistence failures emit a structured `--json` error with nonzero exit and no preceding success payload (JSON output is buffered until save succeeds)

### TestCoverageDatFields (3 tests)
- Verilator's compressed coverage keys (`t` type, `o` comment) are read, and `%XX` field escaping is decoded
- A header-only `coverage.dat` is an error, never a 100% pass
- GTKWave markers reject negative timestamps (GTKWave disables them)

### TestCoverageAndGtkw (2 tests)
- Parse `SystemC::Coverage-3` (`coverage.dat`) rows, compute hit/missed percentages by type, and list uncovered RTL holes
- Render a valid GTKWave `.gtkw` savefile with signal groups, color codes, radix flags, and named timestamp markers (`A`-`Z`)

## End-to-End Tests (`test_full_e2e.py`)

E2E tests invoke the real `verilator` and `verilator_coverage` binaries.

### TestRealVerilatorPipeline (10 tests)
- **`test_full_soc_fifo_verification_flow`**: Full SoC FIFO verification: lint, build, run, VCD hierarchy/slice/find/check-x queries, coverage merge/annotate, `--stats`, and `cov summary`
- **`test_ast_analysis_tbgen_and_waiver_generation`**: Runs `verilator --json-only` with `-GWIDTH=16`, verifies elaborated port widths (`[15:0]`), traces signal fan-in drivers and fan-out loads (`ast trace`), auto-generates a SystemVerilog testbench scaffold (`ast tbgen`), and validates automatic `.vlt` waiver creation via `verilator --waiver-output`
- **`test_ast_typedef_enum_struct_ports`**: Typedef'd ports resolve through `REFDTYPE` (vector and unpacked-array typedefs), enums report their base width as unsupported for scaffolding, and struct ports with undumped member dtypes report unknown width instead of one bit
- **`test_ast_instances_timing_guards_and_display`**: Instance module names resolve from `CELL.modp`, single-statement `if/else` guards surface as `cond(...)`, and `$display` operand reads count as loads
- **`test_ast_timing_delays_and_string_params`**: AST generation accepts delay-bearing RTL (`--timing` plus project flags) and string parameter overrides emit valid SV literals in a scaffold that lints clean
- **`test_assertion_failures_fail_the_run`**: Default build flags enable `--assert`, so a failing immediate assertion fails `sim run`
- **`test_waiver_regeneration_preserves_rules_and_undo`**: Regenerating an attached waiver preserves user-authored rules, and the session mirror keeps undo from deleting generator-written content
- **`test_ast_string_parameter_with_inner_quote`**: String parameter overrides keep inner quote escapes, and the generated scaffold lints clean
- **`test_waiver_failure_and_undo_restore`**: A failed waiver generation leaves the session untouched, and undo restores a hand-written file the session never mirrored
- **`test_ast_tbgen_unpacked_array_ports`**: Resolves unpacked array port dtypes (`logic [7:0] lanes [0:3]`), multidimensional packed ports (`logic [1:0][7:0]`), all native integral port widths (`byte`/`shortint`/`int`/`longint`/`time`), and real-valued ports including real arrays; lints the generated testbench against the DUT

### TestCliSubprocess (5 tests)
- Verifies `cli-anything-verilator --json` subprocess execution for `sim version` and `project new`
- Malformed / invalid `-p` project JSON produces a structured `--json` error with nonzero exit, never a traceback
- Click usage errors (`--timeout abc`) produce a structured `--json` error that names the option and keeps click's exit code 2
- The explicit `--json repl` subcommand streams each command's JSON response immediately (verified before `quit` is sent)
- A failing REPL command answers with structured JSON and the session stays alive

## Running

```bash
cd verilator/agent-harness
python3 -m pytest cli_anything/verilator/tests/ -v
```

## Test Results

```
============================= test session starts ==============================
platform linux -- Python 3.13.12, pytest-9.0.3, pluggy-1.5.0
rootdir: verilator/agent-harness
collected 64 items
collected 68 items

cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_create_save_open_project PASSED [  1%]
cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_sources_defines_params_and_undo_redo PASSED [  2%]
cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_set_top_rescopes_parameter_overrides PASSED [  4%]
cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_generate_filelist PASSED [  5%]
cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_waiver_rule_management PASSED [  7%]
cli_anything/verilator/tests/test_core.py::TestDiagnosticsParser::test_parse_verilator_warnings_and_errors PASSED [  9%]
cli_anything/verilator/tests/test_core.py::TestDiagnosticsParser::test_parse_verilator_warnings_and_errors PASSED [  8%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_hierarchy PASSED [ 10%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_slice_and_radix PASSED [ 12%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_find_condition PASSED [ 14%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_check_x PASSED [ 15%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_uvm_zero_summary_not_flagged_as_failure PASSED [ 17%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_compact_multirecord_lines PASSED [ 18%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_run_uses_recorded_build_binary_across_cwd PASSED [ 20%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_uvm_nonzero_catcher_stats_not_failures PASSED [ 21%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_config_commands_preserve_unspecified_options PASSED [ 23%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_attaching_waiver_invalidates_build PASSED [ 25%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_open_project_fills_missing_keys PASSED [ 26%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_uvm_info_mentioning_error_not_failure PASSED [ 28%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_run_rejects_stale_build_after_input_change PASSED [ 29%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_collector_config_invalidates_build PASSED [ 31%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_undo_invalidates_replaced_sim_artifacts PASSED [ 32%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_trace_rename_relocates_default_output PASSED [ 34%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_run_rejects_uncleanable_stale_artifacts PASSED [ 35%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_open_project_invalidates_replaced_artifacts PASSED [ 37%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_live_session_resolver_revalidates_artifacts PASSED [ 39%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_trace_rename_relocates_custom_output PASSED [ 40%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_wrapped_vector_records PASSED [ 42%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_multiline_comment_terminator_records PASSED [ 43%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_input_change_without_build_record_blocks_run PASSED [ 45%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_trace_rename_relocates_nested_output PASSED [ 46%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_header_and_directive_line_remainders PASSED [ 48%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_leading_comment_never_parses_as_records PASSED [ 50%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_bare_enddefinitions_and_packed_header PASSED [ 51%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_hierarchy_pattern_hides_filtered_scopes PASSED [ 53%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_wrapped_header_declarations PASSED [ 54%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_slice_and_radix PASSED [ 11%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_find_condition PASSED [ 13%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_check_x PASSED [ 14%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_uvm_zero_summary_not_flagged_as_failure PASSED [ 16%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_compact_multirecord_lines PASSED [ 17%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_run_uses_recorded_build_binary_across_cwd PASSED [ 19%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_uvm_nonzero_catcher_stats_not_failures PASSED [ 20%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_config_commands_preserve_unspecified_options PASSED [ 22%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_attaching_waiver_invalidates_build PASSED [ 23%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_open_project_fills_missing_keys PASSED [ 25%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_uvm_info_mentioning_error_not_failure PASSED [ 26%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_run_rejects_stale_build_after_input_change PASSED [ 27%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_collector_config_invalidates_build PASSED [ 29%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_undo_invalidates_replaced_sim_artifacts PASSED [ 30%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_trace_rename_relocates_default_output PASSED [ 32%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_run_rejects_uncleanable_stale_artifacts PASSED [ 33%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_open_project_invalidates_replaced_artifacts PASSED [ 35%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_live_session_resolver_revalidates_artifacts PASSED [ 36%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_trace_rename_relocates_custom_output PASSED [ 38%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_wrapped_vector_records PASSED [ 39%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_multiline_comment_terminator_records PASSED [ 41%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_input_change_without_build_record_blocks_run PASSED [ 42%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_trace_rename_relocates_nested_output PASSED [ 44%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_header_and_directive_line_remainders PASSED [ 45%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_leading_comment_never_parses_as_records PASSED [ 47%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_bare_enddefinitions_and_packed_header PASSED [ 48%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_ancestor_scopes_and_packed_header_commands PASSED [ 50%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_bare_enddefinitions_same_line_records PASSED [ 51%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_vector_id_after_directive_and_dollar_ids PASSED [ 52%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_hierarchy_pattern_hides_filtered_scopes PASSED [ 54%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_hierarchy_pattern_scope_and_empty_scopes PASSED [ 57%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_query_edge_windows PASSED [ 57%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_resolver_refuses_when_latest_run_has_no_artifact PASSED [ 59%]
cli_anything/verilator/tests/test_core.py::TestAstTracing::test_cell_pin_rw_counts_as_driver_and_load PASSED [ 60%]
cli_anything/verilator/tests/test_core.py::TestAstTracing::test_case_item_reads_count_as_loads PASSED [ 62%]
cli_anything/verilator/tests/test_core.py::TestAstTracing::test_cell_pin_rw_counts_as_driver_and_load PASSED [ 61%]
cli_anything/verilator/tests/test_core.py::TestAstTracing::test_packed_struct_port_width PASSED [ 64%]
cli_anything/verilator/tests/test_core.py::TestAstTracing::test_packed_array_of_struct_stays_unknown PASSED [ 65%]
cli_anything/verilator/tests/test_core.py::TestCoverageDatFields::test_header_only_coverage_is_not_a_clean_pass PASSED [ 71%]
cli_anything/verilator/tests/test_core.py::TestCoverageDatFields::test_gtkw_marker_rejects_negative_timestamp PASSED [ 73%]
cli_anything/verilator/tests/test_core.py::TestAstTracing::test_packed_array_of_struct_stays_unknown PASSED [ 66%]
cli_anything/verilator/tests/test_core.py::TestAstTracing::test_array_dtype_without_element_is_unsupported PASSED [ 67%]
cli_anything/verilator/tests/test_core.py::TestAstTracing::test_unpacked_composite_port_rejected PASSED [ 69%]
cli_anything/verilator/tests/test_core.py::TestCliJsonOutput::test_json_autosave_failure_emits_structured_error PASSED [ 70%]
cli_anything/verilator/tests/test_core.py::TestCoverageDatFields::test_short_keys_and_percent_escapes PASSED [ 72%]
cli_anything/verilator/tests/test_core.py::TestCoverageDatFields::test_header_only_coverage_is_not_a_clean_pass PASSED [ 73%]
cli_anything/verilator/tests/test_core.py::TestCoverageDatFields::test_gtkw_marker_rejects_negative_timestamp PASSED [ 75%]
cli_anything/verilator/tests/test_core.py::TestCoverageAndGtkw::test_parse_and_summarize_coverage PASSED [ 76%]
cli_anything/verilator/tests/test_core.py::TestCoverageAndGtkw::test_gtkw_generation PASSED [ 76%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_full_soc_fifo_verification_flow PASSED [ 78%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_ast_analysis_tbgen_and_waiver_generation PASSED [ 79%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_ast_typedef_enum_struct_ports PASSED [ 81%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_ast_instances_timing_guards_and_display PASSED [ 82%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_ast_timing_delays_and_string_params PASSED [ 84%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_ast_string_parameter_with_inner_quote PASSED [ 85%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_waiver_failure_and_undo_restore PASSED [ 87%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_ast_analysis_tbgen_and_waiver_generation PASSED [ 80%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_ast_instances_timing_guards_and_display PASSED [ 83%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_ast_timing_delays_and_string_params PASSED [ 85%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_ast_string_parameter_with_inner_quote PASSED [ 86%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_waiver_failure_and_undo_restore PASSED [ 88%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_assertion_failures_fail_the_run PASSED [ 89%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_waiver_regeneration_preserves_rules_and_undo PASSED [ 90%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_waiver_regeneration_preserves_rules_and_undo PASSED [ 91%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_ast_tbgen_unpacked_array_ports PASSED [ 92%]
cli_anything/verilator/tests/test_full_e2e.py::TestCliSubprocess::test_cli_json_commands PASSED [ 94%]
cli_anything/verilator/tests/test_full_e2e.py::TestCliSubprocess::test_cli_json_project_load_error PASSED [ 95%]
cli_anything/verilator/tests/test_full_e2e.py::TestCliSubprocess::test_cli_json_repl_responds_per_command PASSED [ 97%]
cli_anything/verilator/tests/test_full_e2e.py::TestCliSubprocess::test_cli_json_usage_error PASSED [ 98%]
cli_anything/verilator/tests/test_full_e2e.py::TestCliSubprocess::test_cli_json_repl_error_response PASSED [100%]Running teardown with pytest sessionfinish...

============================= 64 passed in 18.31s ==============================
============================= 68 passed in 17.38s ==============================
```
