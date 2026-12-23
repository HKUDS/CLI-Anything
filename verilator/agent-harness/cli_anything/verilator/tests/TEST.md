# Verilator CLI Harness - Test Documentation

## Test Inventory

| File | Test Classes | Test Count | Focus |
|------|-------------|------------|-------|
| `test_core.py` | 6 | 30 | Unit tests for project lifecycle, waivers, filelist, diagnostics parser, VCD waveform queries, simulation execution integrity, AST pin/case tracing, CLI JSON error handling, coverage parser, GTKWave savefile |
| `test_full_e2e.py` | 2 | 6 | E2E workflows: real Verilator 5.x FIFO simulation, VCD queries, coverage merge/annotate, `--stats`, elaborated AST (`--json-only`) port/driver/load analysis, TB generation (incl. packed/unpacked arrays, native integral and real ports), `.vlt` waiver generation, CLI subprocess and streaming JSON REPL |
| **Total** | **8** | **36** | |

## Unit Tests (`test_core.py`)

All unit tests use synthetic in-memory data (`SAMPLE_VCD`, `SAMPLE_COV_DAT`). No Verilator binary is required.

### TestSessionAndProject (5 tests)
- Create, save, and reopen a Verilator project JSON
- Manage RTL sources, `+define+`, `-G` parameters, and 50-step `session undo / redo`
- Generate standard EDA `.f` filelists (`+incdir+`, `+define+`, waivers, sources)
- Create and attach `.vlt` waiver rules (`lint_off -rule ...`)
- Changing the project top re-scopes `-G` parameter overrides (cleared for the new top, restored by undo)

### TestDiagnosticsParser (1 test)
- Parse `%Warning-<CODE>` and `%Error` lines into structured `{severity, code, file, line, column, message}` objects

### TestWaveformEngine (19 tests)
- Extract VCD scope hierarchy, timescale, and wildcard-filtered signal metadata (`wave hier`)
- Query time-windowed signal slices with state reconstruction and hex/bin/dec radix formatting (`wave slice`)
- Search timestamps satisfying multi-signal boolean conditions (`wave find`)
- Detect signals in `X` or `Z` state at a specific timestamp (`wave check-x`)
- Clean UVM runs with zero-count report summaries are not flagged as failures; recorded failed builds block `sim run`
- Parse compact VCD bodies with multiple value-change records per line (`x! 1"`), multiple timestamps on one line (`#0 0! #10 1!`), values inside one-line `$dumpvars ... $end` blocks, inline `$comment ... $end` blocks, and vector records wrapped across lines with single- or multi-character id codes — without dropping updates, phantom transitions, or corrupting transition times
- Execute the recorded successful-build binary after reopening a project from another working directory; reject overwritten binaries via mtime check
- Nonzero UVM report-catcher statistics (demoted/caught reports) are not failures; genuine severity records are still detected
- UVM severity matches at record headers only — UVM_INFO messages mentioning UVM_ERROR/UVM_FATAL do not fail passing runs
- Compile-input changes mark the recorded build stale and block `sim run` until rebuild; undo restores runnability
- Collector compile options (coverage enable/mode, trace enable/format/depth) invalidate the build; artifact filename changes do not
- Undo invalidates restored `last_sim` artifact references whose files were replaced by later runs; automatic VCD/coverage path resolution and GTKWave export refuse invalidated artifacts instead of falling back to the replaced files (explicit overrides still work)
- Trace-config renames reconcile the testbench's default `$dumpfile` output into the configured target; stale default traces are purged, never published
- Pre-run artifact cleanup failures abort the run instead of publishing the previous run's files as current results
- Reopening a saved project validates artifact mtimes and rejects measurements overwritten by another project's run in a shared directory
- Live-session automatic resolution and GTKWave export revalidate artifact timestamps without reopen/undo
- Trace-config renames relocate custom-named `$dumpfile` outputs via pre-run freshness snapshots; unrelated pre-existing traces stay untouched
- When the latest run produced no artifact, automatic resolution/export refuses configured-path fallback to older files (explicit overrides still work)

### TestAstTracing (2 tests)
- Bidirectional (`RW`) cell pin references count as both drivers and loads; `RD`/`WR` stay exclusive (synthetic AST, no backend)
- One-hot `case (1'b1)` item conditions (`state[0]`, `state[1]`) count as `case_item` loads of the selector bus

### TestCliJsonOutput (1 test)
- Auto-save persistence failures emit a structured `--json` error with nonzero exit and no preceding success payload (JSON output is buffered until save succeeds)

### TestCoverageAndGtkw (2 tests)
- Parse `SystemC::Coverage-3` (`coverage.dat`) rows, compute hit/missed percentages by type, and list uncovered RTL holes
- Render a valid GTKWave `.gtkw` savefile with signal groups, color codes, radix flags, and named timestamp markers (`A`-`Z`)

## End-to-End Tests (`test_full_e2e.py`)

E2E tests invoke the real `verilator` and `verilator_coverage` binaries.

### TestRealVerilatorPipeline (3 tests)
- **`test_full_soc_fifo_verification_flow`**: Compiles and simulates a parameterized SystemVerilog synchronous FIFO (`sync_fifo` + `tb_fifo`), verifies VCD generation, runs headless `wave hier`/`find`/`slice`/`check-x`, summarizes and merges `coverage.dat`, runs `verilator_coverage --annotate`, collects `--stats --stats-vars` metrics, and exports a `.gtkw` debug session.
- **`test_ast_analysis_tbgen_and_waiver_generation`**: Runs `verilator --json-only` with `-GWIDTH=16`, verifies elaborated port widths (`[15:0]`), traces signal fan-in drivers and fan-out loads (`ast trace`), auto-generates a SystemVerilog testbench scaffold (`ast tbgen`), and validates automatic `.vlt` waiver creation via `verilator --waiver-output`.
- **`test_ast_tbgen_unpacked_array_ports`**: Resolves unpacked array port dtypes (`logic [7:0] lanes [0:3]`), multidimensional packed ports (`logic [1:0][7:0]`, full 16-bit width with every dimension preserved), all native integral port widths (`byte`/`shortint`/`int`/`longint`/`time`, synthesized packed ranges), and real-valued ports including real arrays (`real samples [0:3] = '{default: 0.0};`); generates a scaffold with packed ranges before and unpacked dimensions after the identifier plus array assignment-pattern initializers, and lints the generated testbench against the DUT.

### TestCliSubprocess (3 tests)
- Verifies `cli-anything-verilator --json` subprocess execution for `sim version` and `project new`.
- Malformed / invalid `-p` project JSON produces a structured `--json` error with nonzero exit, never a traceback.
- The explicit `--json repl` subcommand streams each command's JSON response immediately (verified before `quit` is sent).

## Test Results

```
============================= test session starts ==============================
platform linux -- Python 3.13.12, pytest-9.0.3, pluggy-1.5.0
rootdir: verilator/agent-harness
collected 36 items

cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_create_save_open_project PASSED [  2%]
cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_sources_defines_params_and_undo_redo PASSED [  5%]
cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_set_top_rescopes_parameter_overrides PASSED [  8%]
cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_generate_filelist PASSED [ 11%]
cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_waiver_rule_management PASSED [ 13%]
cli_anything/verilator/tests/test_core.py::TestDiagnosticsParser::test_parse_verilator_warnings_and_errors PASSED [ 16%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_hierarchy PASSED [ 19%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_slice_and_radix PASSED [ 22%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_find_condition PASSED [ 25%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_check_x PASSED [ 27%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_uvm_zero_summary_not_flagged_as_failure PASSED [ 30%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_compact_multirecord_lines PASSED [ 33%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_run_uses_recorded_build_binary_across_cwd PASSED [ 36%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_uvm_nonzero_catcher_stats_not_failures PASSED [ 38%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_uvm_info_mentioning_error_not_failure PASSED [ 41%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_run_rejects_stale_build_after_input_change PASSED [ 44%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_collector_config_invalidates_build PASSED [ 47%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_undo_invalidates_replaced_sim_artifacts PASSED [ 50%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_trace_rename_relocates_default_output PASSED [ 52%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_run_rejects_uncleanable_stale_artifacts PASSED [ 55%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_open_project_invalidates_replaced_artifacts PASSED [ 58%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_live_session_resolver_revalidates_artifacts PASSED [ 61%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_trace_rename_relocates_custom_output PASSED [ 63%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_wrapped_vector_records PASSED [ 66%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_resolver_refuses_when_latest_run_has_no_artifact PASSED [ 69%]
cli_anything/verilator/tests/test_core.py::TestAstTracing::test_cell_pin_rw_counts_as_driver_and_load PASSED [ 72%]
cli_anything/verilator/tests/test_core.py::TestAstTracing::test_case_item_reads_count_as_loads PASSED [ 75%]
cli_anything/verilator/tests/test_core.py::TestCliJsonOutput::test_json_autosave_failure_emits_structured_error PASSED [ 77%]
cli_anything/verilator/tests/test_core.py::TestCoverageAndGtkw::test_parse_and_summarize_coverage PASSED [ 80%]
cli_anything/verilator/tests/test_core.py::TestCoverageAndGtkw::test_gtkw_generation PASSED [ 83%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_full_soc_fifo_verification_flow PASSED [ 86%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_ast_analysis_tbgen_and_waiver_generation PASSED [ 88%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_ast_tbgen_unpacked_array_ports PASSED [ 91%]
cli_anything/verilator/tests/test_full_e2e.py::TestCliSubprocess::test_cli_json_commands PASSED [ 94%]
cli_anything/verilator/tests/test_full_e2e.py::TestCliSubprocess::test_cli_json_project_load_error PASSED [ 97%]
cli_anything/verilator/tests/test_full_e2e.py::TestCliSubprocess::test_cli_json_repl_responds_per_command PASSED [100%]

============================== 36 passed in 4.61s ==============================
```
