# Verilator CLI Harness - Test Documentation

## Test Inventory

| File | Test Classes | Test Count | Focus |
|------|-------------|------------|-------|
| `test_core.py` | 5 | 23 | Unit tests for project lifecycle, waivers, filelist, diagnostics parser, VCD waveform queries, simulation execution integrity, AST pin tracing, coverage parser, GTKWave savefile |
| `test_full_e2e.py` | 2 | 4 | E2E workflows: real Verilator 5.x FIFO simulation, VCD queries, coverage merge/annotate, `--stats`, elaborated AST (`--json-only`) port/driver/load analysis, TB generation (incl. unpacked array and native integral ports), `.vlt` waiver generation, CLI subprocess |
| **Total** | **7** | **27** | |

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

### TestWaveformEngine (14 tests)
- Extract VCD scope hierarchy, timescale, and wildcard-filtered signal metadata (`wave hier`)
- Query time-windowed signal slices with state reconstruction and hex/bin/dec radix formatting (`wave slice`)
- Search timestamps satisfying multi-signal boolean conditions (`wave find`)
- Detect signals in `X` or `Z` state at a specific timestamp (`wave check-x`)
- Clean UVM runs with zero-count report summaries are not flagged as failures; recorded failed builds block `sim run`
- Parse compact VCD bodies with multiple value-change records per line (`x! 1"`), timestamps sharing a line with changes (`#10 1!`), and values inside one-line `$dumpvars ... $end` blocks without dropping updates
- Execute the recorded successful-build binary after reopening a project from another working directory; reject overwritten binaries via mtime check
- Nonzero UVM report-catcher statistics (demoted/caught reports) are not failures; genuine severity records are still detected
- Compile-input changes mark the recorded build stale and block `sim run` until rebuild; undo restores runnability
- Collector compile options (coverage enable/mode, trace enable/format/depth) invalidate the build; artifact filename changes do not
- Undo invalidates restored `last_sim` artifact references whose files were replaced by later runs; automatic VCD/coverage path resolution and GTKWave export refuse invalidated artifacts instead of falling back to the replaced files (explicit overrides still work)
- Trace-config renames reconcile the testbench's default `$dumpfile` output into the configured target; stale default traces are purged, never published
- Pre-run artifact cleanup failures abort the run instead of publishing the previous run's files as current results
- Reopening a saved project validates artifact mtimes and rejects measurements overwritten by another project's run in a shared directory

### TestAstTracing (1 test)
- Bidirectional (`RW`) cell pin references count as both drivers and loads; `RD`/`WR` stay exclusive (synthetic AST, no backend)

### TestCoverageAndGtkw (2 tests)
- Parse `SystemC::Coverage-3` (`coverage.dat`) rows, compute hit/missed percentages by type, and list uncovered RTL holes
- Render a valid GTKWave `.gtkw` savefile with signal groups, color codes, radix flags, and named timestamp markers (`A`-`Z`)

## End-to-End Tests (`test_full_e2e.py`)

E2E tests invoke the real `verilator` and `verilator_coverage` binaries.

### TestRealVerilatorPipeline (3 tests)
- **`test_full_soc_fifo_verification_flow`**: Compiles and simulates a parameterized SystemVerilog synchronous FIFO (`sync_fifo` + `tb_fifo`), verifies VCD generation, runs headless `wave hier`/`find`/`slice`/`check-x`, summarizes and merges `coverage.dat`, runs `verilator_coverage --annotate`, collects `--stats --stats-vars` metrics, and exports a `.gtkw` debug session.
- **`test_ast_analysis_tbgen_and_waiver_generation`**: Runs `verilator --json-only` with `-GWIDTH=16`, verifies elaborated port widths (`[15:0]`), traces signal fan-in drivers and fan-out loads (`ast trace`), auto-generates a SystemVerilog testbench scaffold (`ast tbgen`), and validates automatic `.vlt` waiver creation via `verilator --waiver-output`.
- **`test_ast_tbgen_unpacked_array_ports`**: Resolves unpacked array port dtypes (`logic [7:0] lanes [0:3]`) and all native integral port widths (`byte`/`shortint`/`int`/`longint`/`time`, synthesized packed ranges), generates a scaffold with packed ranges before and unpacked dimensions after the identifier plus an array assignment-pattern initializer, and lints the generated testbench against the DUT.

### TestCliSubprocess (1 test)
- Verifies `cli-anything-verilator --json` subprocess execution for `sim version` and `project new`.

## Test Results

```
============================= test session starts ==============================
platform linux -- Python 3.13.12, pytest-9.0.3, pluggy-1.5.0
rootdir: verilator/agent-harness
collected 27 items

cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_create_save_open_project PASSED [  3%]
cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_sources_defines_params_and_undo_redo PASSED [  7%]
cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_set_top_rescopes_parameter_overrides PASSED [ 11%]
cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_generate_filelist PASSED [ 14%]
cli_anything/verilator/tests/test_core.py::TestSessionAndProject::test_waiver_rule_management PASSED [ 18%]
cli_anything/verilator/tests/test_core.py::TestDiagnosticsParser::test_parse_verilator_warnings_and_errors PASSED [ 22%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_hierarchy PASSED [ 25%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_slice_and_radix PASSED [ 29%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_find_condition PASSED [ 33%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_check_x PASSED [ 37%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_uvm_zero_summary_not_flagged_as_failure PASSED [ 40%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_vcd_compact_multirecord_lines PASSED [ 44%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_run_uses_recorded_build_binary_across_cwd PASSED [ 48%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_uvm_nonzero_catcher_stats_not_failures PASSED [ 51%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_run_rejects_stale_build_after_input_change PASSED [ 55%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_collector_config_invalidates_build PASSED [ 59%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_undo_invalidates_replaced_sim_artifacts PASSED [ 62%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_trace_rename_relocates_default_output PASSED [ 66%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_run_rejects_uncleanable_stale_artifacts PASSED [ 70%]
cli_anything/verilator/tests/test_core.py::TestWaveformEngine::test_open_project_invalidates_replaced_artifacts PASSED [ 74%]
cli_anything/verilator/tests/test_core.py::TestAstTracing::test_cell_pin_rw_counts_as_driver_and_load PASSED [ 77%]
cli_anything/verilator/tests/test_core.py::TestCoverageAndGtkw::test_parse_and_summarize_coverage PASSED [ 81%]
cli_anything/verilator/tests/test_core.py::TestCoverageAndGtkw::test_gtkw_generation PASSED [ 85%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_full_soc_fifo_verification_flow PASSED [ 88%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_ast_analysis_tbgen_and_waiver_generation PASSED [ 92%]
cli_anything/verilator/tests/test_full_e2e.py::TestRealVerilatorPipeline::test_ast_tbgen_unpacked_array_ports PASSED [ 96%]
cli_anything/verilator/tests/test_full_e2e.py::TestCliSubprocess::test_cli_json_commands PASSED [100%]

============================== 27 passed in 5.34s ==============================
```
