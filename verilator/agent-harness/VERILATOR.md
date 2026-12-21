# Verilator — CLI-Anything Architecture & SOP

## 1. Purpose

`cli-anything-verilator` bridges AI coding/verification agents and **Verilator** (the open-source SystemVerilog simulator and lint system). In SoC design verification (DV), engineers spend significant time context-switching between terminal logs, waveform viewers (nWave / GTKWave), and coverage reports. This harness provides a unified, stateful, `--json`-first CLI covering the complete closed-loop verification flow:

1. **Project & Filelist Management (`project`)** — Stateful JSON project managing RTL sources, `+incdir+`, `+define+`, parameter overrides (`-G`), trace settings, and EDA `.f` filelist generation.
2. **Structured Lint & Simulation (`sim`)** — Invokes real `verilator --lint-only` and `verilator --binary`, parsing `%Warning-<CODE>` and `%Error` lines into file/line/column JSON objects, and scanning simulation stdout for `$error`, `$fatal`, and `UVM_ERROR`/`UVM_FATAL` timestamps.
3. **Headless Waveform Queries (`wave`)** — Native VCD parser enabling agents to browse signal hierarchies (`hier`), slice signal transitions in a time window (`slice`), search timestamps matching multi-signal boolean conditions (`find`), and scan for `X`/`Z` propagation (`check-x`) without launching a GUI.
4. **Coverage Closure Analysis (`cov`)** — Parses Verilator `SystemC::Coverage-3` (`coverage.dat`) files to report line/toggle/user coverage percentages and pinpoint uncovered RTL lines (`holes`), plus delegates to `verilator_coverage --annotate`.
5. **Engineer Waveform Handoff (`gtkw`)** — Generates structured `.gtkw` savefiles with signal groups, color highlights, radixes, and named timestamp markers (`A`-`Z`).
