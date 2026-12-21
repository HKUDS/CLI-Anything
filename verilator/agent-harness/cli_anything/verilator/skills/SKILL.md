---
name: "cli-anything-verilator"
description: >-
  Agent-native stateful CLI for Verilator SystemVerilog simulation, elaborated AST structural analysis
  (modules, resolved port widths, driver/load fan-in/fan-out tracing, testbench generation),
  lint waiver management, headless VCD waveform debugging, coverage merging/hole analysis, and GTKWave (.gtkw) session generation.
---

# cli-anything-verilator

A stateful command-line interface for **SoC & RTL verification with Verilator**. Designed for AI agents to inspect elaborated AST structures, lint, manage `.vlt` waivers, compile, simulate, query VCD waveforms headlessly, merge and analyze coverage holes, and prepare GTKWave `.gtkw` debug sessions without needing a GUI.

## Installation

```bash
cd verilator/agent-harness
pip install -e .
```

**Prerequisites:**
- Python 3.10+
- `verilator` (>= 5.0) and `verilator_coverage` on `PATH`

## Command Groups

### `project` — RTL, Waiver & Filelist Configuration
| Command | Description |
|---|---|
| `new` | Create a new Verilator project JSON (`--name`, `--top`, `--work-dir`, `--trace-format`, `-o`) |
| `open` | Open an existing project JSON |
| `save` | Save active project state to JSON |
| `info` | Inspect project sources, waivers, defines, parameters, trace/coverage config |
| `add-source` | Add SystemVerilog/Verilog/C++ source files |
| `remove-source` | Remove a source file from the project |
| `add-incdir` | Add `+incdir+` include search directories |
| `add-waiver` | Attach an existing `.vlt` waiver configuration file |
| `waive-rule` | Append a `lint_off -rule <RULE>` entry to a `.vlt` file and attach it |
| `set-define` | Add or update `+define+KEY=VALUE` macro |
| `set-param` | Override a top-level Verilog parameter (`-GKEY=VALUE`) |
| `set-top` | Set the top-level module name |
| `trace-config` | Configure `--trace` / `--trace-fst` and trace output filename |
| `coverage-config` | Enable `--coverage` (`all`, `line`, `toggle`, `user`) |
| `filelist` | Export a standard EDA `.f` filelist |

### `ast` — Elaborated AST Structural Analysis & Testbench Generation (nTrace / nSchema style)
| Command | Description |
|---|---|
| `modules` | Run `verilator --json-only` and list all elaborated modules, instance hierarchy (`CELL`), and evaluated parameters |
| `ports` | Extract module ports, internal signals, and **post-elaboration evaluated bit widths** (`--module`) |
| `trace` | Trace all AST driver statements (`ASSIGN`/`ASSIGNDLY`/`ASSIGNW`/`CELL_PIN_OUT` fan-in) and load references (fan-out) with exact file/line locations (`--signal`, `--module`) |
| `tbgen` | Generate a zero-hallucination SystemVerilog testbench scaffold from the elaborated AST port table (`--module`, `-o`) |

### `sim` — Lint, Waiver Generation, Stats, Build, and Run
| Command | Description |
|---|---|
| `version` | Report installed `verilator` version and git revision |
| `lint` | Run `verilator --lint-only --sv --timing -Wall` and return structured file/line diagnostics |
| `gen-waiver` | Run `verilator --waiver-output` to auto-generate `.vlt` waiver rules from current warnings (`--activate`, `--attach`) |
| `stats` | Run `verilator --stats --stats-vars` and report total user signal bits, width distribution, AST node counts, and peak memory |
| `build` | Compile RTL + testbench into an executable binary (`verilator --binary`) |
| `run` | Execute the compiled binary, capture `$error`/`$fatal`/`UVM_ERROR` failures, and locate generated `.vcd`/`coverage.dat` |

### `wave` — Headless VCD Waveform Inspection (nWave-style)
| Command | Description |
|---|---|
| `hier` | List scopes, signals, and bit widths (`--scope`, `--pattern "*axi*"`) |
| `slice` | Extract signal values and transitions in `[--from, --to]` time window (`--radix hex|bin|dec|raw`) |
| `find` | Search timestamps where signal conditions hold (e.g. `--cond "awvalid==1" --cond "awready==1"`) |
| `check-x` | Scan signals for unknown `X`/`Z` states at a given timestamp (`--at`) |

### `cov` — Coverage Merging & Hole Analysis
| Command | Description |
|---|---|
| `summary` | Parse `coverage.dat` to compute total %, breakdown by type (`line`/`toggle`/`user`), and list uncovered holes |
| `merge` | Merge multiple regression `.dat` files into one via `verilator_coverage --write` |
| `annotate` | Run `verilator_coverage --annotate` to produce line-annotated RTL source files |

### `gtkw` — Human-Handoff GTKWave (`.gtkw`) Builder
| Command | Description |
|---|---|
| `add-group` | Group signals with display radix (`hex`/`bin`/`dec`/`ascii`) and highlight color |
| `add-marker` | Place a named marker flag (`A`-`Z`) at a key timestamp (e.g., error cycle) |
| `set-window` | Set initial scroll start timestamp and zoom factor |
| `export` | Write a complete `.gtkw` savefile ready for `gtkwave sim.vcd debug.gtkw` |

### `session` — Undo / Redo & History
| Command | Description |
|---|---|
| `status` | Show active project status and undo/redo stack depth |
| `undo` | Revert the last project mutation (up to 50 steps) |
| `redo` | Replay the last undone mutation |
| `history` | Show chronological list of session actions |

## Agent Verification Workflow Example

```bash
# 1. Create project and register RTL
cli-anything-verilator --json -p tb.json project new --name axi_fifo_tb --top sync_fifo
cli-anything-verilator --json -p tb.json project add-source rtl/sync_fifo.sv

# 2. Inspect elaborated AST ports, trace signal drivers/loads, and generate TB scaffold
cli-anything-verilator --json -p tb.json ast modules
cli-anything-verilator --json -p tb.json ast ports --module sync_fifo
cli-anything-verilator --json -p tb.json ast trace --signal count --module sync_fifo
cli-anything-verilator --json -p tb.json ast tbgen --module sync_fifo -o tb/tb_sync_fifo.sv

# 3. Lint, generate/attach waivers, and inspect hardware resource stats
cli-anything-verilator --json -p tb.json sim lint
cli-anything-verilator --json -p tb.json sim gen-waiver -o waiver.vlt --activate --attach
cli-anything-verilator --json -p tb.json sim stats

# 4. Build and run simulation
cli-anything-verilator --json -p tb.json project set-top tb_fifo
cli-anything-verilator --json -p tb.json project add-source tb/tb_fifo.sv
cli-anything-verilator --json -p tb.json sim build --clean
cli-anything-verilator --json -p tb.json sim run

# 5. Headless waveform debug & coverage merge/hole analysis
cli-anything-verilator --json -p tb.json wave find --cond "full==1" --cond "wr_en==1"
cli-anything-verilator --json -p tb.json wave slice -s "clk,wr_en,rd_en,count,full,empty" --from 0 --to 120 --radix hex
cli-anything-verilator --json -p tb.json cov merge -o merged.dat run1.dat run2.dat
cli-anything-verilator --json -p tb.json cov summary --dat merged.dat
```
