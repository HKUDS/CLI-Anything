# Verilator CLI Harness - Test Documentation

## Test Inventory

| File | Test Classes | Test Count | Focus |
|------|-------------|------------|-------|
| `test_core.py` | 14 | 102 | Unit tests for project lifecycle, waivers, filelist, diagnostics parser, VCD waveform queries and parser edge cases, simulation execution integrity (including trace and coverage emission provenance with recorded cwd and relativity, path-matched default purge gating, build-identity and invocation gating, cross-cwd scanning/rebasing/relocation, timeout preservation, and non-UTF-8 output capture), AST pin/case/dtype/declaration-identity tracing, clock/reset inference filtering, enum parameter casts with scope-safe type references and chandle/event ports, scaffold string-literal escaping, CLI JSON error handling, coverage.dat fields, GTKWave savefile |
| `test_full_e2e.py` | 4 | 23 | E2E workflows: real Verilator 5.x FIFO simulation, VCD queries, coverage merge/annotate, `--stats`, elaborated AST (`--json-only`) port/driver/load analysis (typedef/enum/struct, instances, timing, guards, system tasks), TB generation (packed/unpacked arrays, native integral, real/real-typedef/string ports, string parameters, escaped identifiers and dumpfile literals, collision-free instance naming, package enum parameter casts), assertion-failure detection, `.vlt` waiver generation/regeneration (all directive types preserved, activation honoured), CLI subprocess and pure-JSON REPL |
| **Total** | **18** | **125** | |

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

### TestWaveformEngine (45 tests)
- Extract VCD scope hierarchy, timescale, and wildcard-filtered signal metadata (`wave hier`)
- Query time-windowed signal slices with state reconstruction and hex/bin/dec radix formatting (`wave slice`)
- Search timestamps satisfying multi-signal boolean conditions (`wave find`)
- Detect signals in `X` or `Z` state at a specific timestamp (`wave check-x`)
- Clean UVM runs with zero-count report summaries are not flagged as failures; recorded failed builds block `sim run`
- Nonzero UVM report-catcher statistics (demoted/caught reports) are not failures; genuine severity records are still detected
- UVM severity matches at record headers only — UVM_INFO messages mentioning UVM_ERROR/UVM_FATAL do not fail passing runs
- System-task names (`$error`/`$fatal`) inside informational text are not failures, while Verilator `%Error` diagnostics still are
- Informational UVM records (`UVM_INFO`/`UVM_WARNING`) never fail a run, whatever their message text contains
- Parse compact VCD bodies: multiple records per line (`x! 1"`), multiple timestamps per line (`#0 0! #10 1!`), values inside one-line `$dumpvars ... $end`, inline `$comment ... $end` blocks, wrapped vector records with single- or multi-character id codes, and records following a multiline comment terminator
- Records after `$enddefinitions` and after plain `$end` directives on the same line are tokenized, not dropped; header declarations (`$var`, `$scope`, `$timescale`) may wrap physical lines, and several header commands may share a line
- A leading `$comment` chunk (after a wrapped id or a header `$end`) never parses its body as records or timestamps; a `$enddefinitions` without `$end` does not absorb the body and keeps same-line records
- Packed header lines that include `$date`/`$version`/`$comment` parse fully, ancestor scopes that hold only sub-scopes survive, and a vector id code resolves after an intervening directive or comment (including `$`/`b`-leading id codes)
- Comment text that merely ends with `$end` (e.g. `backend$end`) never terminates a comment; `wave hier` accumulates scope ancestors in a single traversal instead of rescanning every signal per scope
- `wave hier --pattern` matches literal array-element names (`arr[0]`), scope filters do not leak sibling scopes sharing a string prefix, signal-less scopes remain discoverable, and scopes filtered out by `--pattern` are not resurrected
- Inverted windows, empty signal lists, and `max_matches=0` return no samples/matches
- Execute the recorded successful-build binary after reopening a project from another working directory; reject overwritten binaries via mtime check
- Compile-input changes mark the recorded build stale and block `sim run` until rebuild — including when no build record exists — and undo restores runnability
- Collector compile options (coverage enable/mode, trace enable/format/depth) invalidate the build; artifact filename changes do not
- Trace/coverage config commands preserve options that were not passed (no silent resets of format, filename, depth, mode, or `.dat` path)
- Attaching a `.vlt` waiver invalidates the recorded build; re-attaching an already attached file does not
- Waiver `--file`/`--match` values are escaped before interpolation, so quotes cannot terminate the generated configuration string
- `open_project` fills missing keys from defaults so partial project JSON cannot produce opaque `KeyError`s
- Undo invalidates restored `last_sim` artifact references whose files were replaced by later runs; automatic VCD/coverage path resolution and GTKWave export refuse invalidated artifacts instead of falling back to the replaced files (explicit overrides still work)
- Reopening a saved project validates artifact mtimes and rejects measurements overwritten by another project's run in a shared directory
- Live-session automatic resolution and GTKWave export revalidate artifact timestamps without reopen/undo
- Trace-config renames reconcile default, custom, and nested-directory `$dumpfile` outputs via pre-run freshness snapshots; stale traces are purged, never published
- The configured trace directory is created before the simulator starts, so a nested `$dumpfile` path works on a fresh `--cwd`
- Retargeting the trace to another directory without rebuilding still reconciles the previously compiled `$dumpfile` path (the previously emitted path is purged and re-detected by existence, so identical rewrites cannot tie on mtime/size)
- A previous run's waveform in another `--cwd` (sibling, parent, or child) is never purged by a later run, while an absolute dump directory outside the cwd stays reconcilable when the cwd is unchanged
- Pre-run artifact cleanup failures abort the run instead of publishing the previous run's files as current results
- When the latest run produced no artifact, automatic resolution/export refuses configured-path fallback to older files (explicit overrides still work)

### TestAstTracing (22 tests)
- Bidirectional (`RW`) cell pin references count as both drivers and loads; `RD`/`WR` stay exclusive (synthetic AST, no backend)
- One-hot `case (1'b1)` item conditions (`state[0]`, `state[1]`) count as `case_item` loads of the selector bus
- Packed struct dtypes resolve member widths when member dtypes are available
- Unpacked composite ports are rejected by scaffolding instead of emitting a one-bit scalar
- Packed arrays of structs propagate unknown element widths instead of crashing, and array dtypes without a resolvable element are unsupported rather than one bit
- String ports are declared as `string` variables and non-simple port names are emitted as escaped SystemVerilog identifiers
- Reserved-word port names (`input`, `logic`, …) are escaped as SystemVerilog identifiers
- Instance cells nested in elaborated scopes (generate blocks) are listed by `ast modules`
- Parameter literals render with their resolved base dtype, so typedef'd string parameters emit valid SV literals
- Task-call arguments (`TASKREF.pinsp`) are traced as loads/drivers by access direction
- Unhandled dtype kinds (dynamic arrays, queues, classes) are flagged unsupported instead of degrading to a one-bit scalar
- References match by declaration identity (`varp` vs `VAR.addr`), so task formals and block-locals shadowing the traced signal are not conflated
- Writes through output/inout arguments of calls nested inside expressions (assignments and conditions) are traced as `CALL_ARG_OUT` drivers; inout actuals count as both driver and load (including in condition read scans), and nested-call writes are counted once
- DUT and generated testbench module names are emitted as escaped SystemVerilog identifiers
- Writes performed by calls inside index expressions are `CALL_ARG_OUT` drivers only, never also direct assignment targets, and RHS call-argument reads stay in the driver's fan-in signals
- Packed arrays of structs flatten to their full resolved width instead of narrowing to the outer dimension
- Parameter names in named overrides are emitted as escaped SystemVerilog identifiers
- Unpacked array ports are excluded from scalar clock/reset inference and keep their dimensions
- Waveform filenames containing `"` or `\` are emitted as escaped SystemVerilog string literals, so an accepted `--vcd` path never yields invalid SV or a silently changed dump path

### TestAstDeclarationIdentity (1 test)
- Declaration identity (`varp` vs `VAR.addr`) decides reference matching before any name fallback, so a declaration whose source name differs from its internal name stays traceable by either spelling while a nested shadow stays excluded (synthetic AST, no backend)

### TestTraceProvenance (10 tests)
- Emission provenance (the path the compiled `$dumpfile` writes) survives a run that produces no waveform, so a later run still reconciles the output after a runtime-only `trace-config --file` retarget; provenance is guarded by build identity
- Relative emission provenance is rebased into a new `--cwd`, so the retargeted output is reconciled there while the earlier run's waveform stays untouched
- Relativity comes from the declared trace configuration, never from containment: an absolute `$dumpfile` is never *rebased* into another `--cwd` (no path is assumed there) and unrelated pre-existing waveforms survive, while an absolute artifact this run actually rewrote is still reconciled to the retargeted `--file`
- The rebased emission parent directory is created before the simulator starts, so a `$dumpfile` that cannot create its own parent still runs
- Emission paths from an older build are never purged or scanned after a rebuild: the new binary writes a different `$dumpfile` path, so the previous build's waveform survives
- Relativity learned for a build survives a runtime retarget to an absolute `--file`, so a later run in another `--cwd` still rebases the compiled relative path instead of reporting no waveform
- A changed runtime invocation (plusarg-selected `$dumpfile`) never purges the previous invocation's waveform archive
- The format-default trace name is purged only when the build *and* runtime invocation match the recorded ones, so a plusarg that moves the dump off the default path — or a rebuild that emits a different `$dumpfile` — leaves the earlier default-named waveform intact
- A rebuild plus `--file` retarget keeps the previous build's default waveform: it is neither purged nor published as the new run's output
- A timeout preserves same-build emission provenance, so the next successful run still reconciles a retargeted `--file`

### TestAstClockInference (1 test)
- Non-integral input ports (`real`, `string`, …), unsupported dtypes, unknown widths, and unpacked arrays are excluded from clock/reset inference, so no bitwise clock stimulus is generated for them

### TestEmissionPurgeGating (5 tests)
- A plusarg that moves the coverage dataset off the default name leaves the earlier default-named dataset intact, and a run that writes no dataset neither deletes nor publishes the previous one
- A build emitting custom artifact names never purges an older build's default waveform or dataset, even across repeated runs in the same `--cwd` (the recorded emission path must equal the default before a non-target default is purged)
- A custom (non-default) coverage emission is discovered and relocated after a `--dat-file` retarget without a rebuild
- A child `--cwd` dataset survives a run in its parent directory (historical coverage paths need an exact cwd match, not containment)
- A relative coverage emission is rebased into a new `--cwd`, so a retargeted `--dat-file` is reconciled there while the earlier cwd's dataset stays untouched

### TestRunOutputCapture (1 test)
- Non-UTF-8 simulator output (e.g. `$write("%c", 8'hff)` UART bytes) still yields a run result instead of aborting result collection

### TestAstEnumTypeScope (2 tests)
- Only package-qualified enum type references are offered for casts; a typedef declared inside the DUT module yields no reference (synthetic typetable, no backend)
- A parameter whose enum type is not visible in the scaffold is rejected with a clear error instead of emitting an out-of-scope cast

### TestAstDtypeHandling (3 tests)
- Enum-typed parameters receive a package-qualified cast (`modes::mode_t'(2'h1)`), preserving the evaluated specialization; plain integral overrides still render
- Unsupported parameters without a renderable type reference are rejected with a clear error instead of emitting an uncast override
- `chandle` and `event` ports keep their dtype in generated scaffolds (`chandle handle = null;`, `event ev;`) instead of degrading to one-bit `logic`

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

### TestRealVerilatorPipeline (15 tests)
- **`test_full_soc_fifo_verification_flow`**: Full SoC FIFO verification: lint, build, run, VCD hierarchy/slice/find/check-x queries, coverage merge/annotate, `--stats`, and `cov summary`
- **`test_ast_analysis_tbgen_and_waiver_generation`**: Runs `verilator --json-only` with `-GWIDTH=16`, verifies elaborated port widths (`[15:0]`), traces signal fan-in drivers and fan-out loads (`ast trace`), auto-generates a SystemVerilog testbench scaffold (`ast tbgen`), and validates automatic `.vlt` waiver creation via `verilator --waiver-output`
- **`test_ast_typedef_enum_struct_ports`**: Typedef'd ports resolve through `REFDTYPE` (vector and unpacked-array typedefs), enums report their base width as unsupported for scaffolding, and struct ports with undumped member dtypes report unknown width instead of one bit
- **`test_ast_instances_timing_guards_and_display`**: Instance module names resolve from `CELL.modp`, single-statement `if/else` guards surface as `cond(...)`, and `$display` operand reads count as loads
- **`test_ast_timing_delays_and_string_params`**: AST generation accepts delay-bearing RTL (`--timing` plus project flags) and string parameter overrides emit valid SV literals in a scaffold that lints clean
- **`test_assertion_failures_fail_the_run`**: Default build flags enable `--assert`, so a failing immediate assertion fails `sim run`
- **`test_waiver_regeneration_preserves_rules_and_undo`**: Regenerating an attached waiver preserves user-authored rules, and the session mirror keeps undo from deleting generator-written content
- **`test_ast_string_parameter_with_inner_quote`**: String parameter overrides keep inner quote escapes, and the generated scaffold lints clean
- **`test_waiver_failure_and_undo_restore`**: A failed waiver generation leaves the session untouched, undo restores a hand-written file the session never mirrored, and undo removes a waiver file that generation created
- **`test_ast_tbgen_unpacked_array_ports`**: Resolves unpacked array port dtypes (`logic [7:0] lanes [0:3]`), multidimensional packed ports (`logic [1:0][7:0]`), all native integral port widths (`byte`/`shortint`/`int`/`longint`/`time`), and real-valued ports including real arrays; lints the generated testbench against the DUT
- **`test_ast_real_typedef_ports`**: Typedef'd real ports (`typedef real voltage_t`) resolve to the base `real` keyword (never a one-bit `logic` connection), including real-array typedefs, and the scaffold lints clean
- **`test_ast_string_ports`**: String ports are declared as `string` variables with an empty-string initializer and the generated scaffold lints clean against the DUT
- **`test_waiver_regeneration_preserves_all_directives`**: Regeneration keeps every prior directive (`lint_on`, `coverage_off`, …) with its original relative order, appending only newly generated rules
- **`test_waiver_activation_of_retained_suggestion`**: Regenerating with `--activate` activates a retained commented suggestion instead of deduplicating it away
- **`test_tbgen_escaped_dumpfile_compiles`**: A `--vcd` filename containing a quote and a backslash is emitted as an escaped SV string literal, and the generated scaffold lints clean on real Verilator

### TestCliSubprocess (6 tests)
- Verifies `cli-anything-verilator --json` subprocess execution for `sim version` and `project new`
- Malformed / invalid `-p` project JSON produces a structured `--json` error with nonzero exit, never a traceback
- Click usage errors (`--timeout abc`) produce a structured `--json` error that names the option and keeps click's exit code 2
- The explicit `--json repl` subcommand streams each command's JSON response immediately (verified before `quit` is sent)
- A failing REPL command answers with structured JSON and the session stays alive
- In `--json` mode the REPL writes only JSON to stdout (no banner, prompt, or goodbye)

### TestAstIdentifierHandling (1 test)
- Escaped-identifier ports expose their source name (never Verilator's mangled form), a port named `dut` no longer collides with the instance identifier, the scaffold lints clean against the DUT, and tracing resolves declarations by source name

### TestAstEnumParameters (1 test)
- A DUT with a package enum parameter generates a scaffold whose cast override (`modes::mode_t'(…)`) lints clean against the DUT on real Verilator

## Running

```bash
cd verilator/agent-harness
python3 -m pytest cli_anything/verilator/tests/ -v
```

## Test Results

Latest run: **125 passed** (102 unit + 23 e2e) — Python 3.13.12, pytest 9.0.3, Verilator 5.032.

Reproduce the full per-test listing with the command above.
