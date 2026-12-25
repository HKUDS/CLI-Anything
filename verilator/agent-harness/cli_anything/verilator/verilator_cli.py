#!/usr/bin/env python3
"""cli-anything-verilator — Agent-native stateful CLI for Verilator & VCD/GTKWave workflows."""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path
from typing import Any

import click

from cli_anything.verilator import __version__
from cli_anything.verilator.core import ast_analyzer as ast_mod
from cli_anything.verilator.core import coverage as cov_mod
from cli_anything.verilator.core import gtkw as gtkw_mod
from cli_anything.verilator.core import project as proj_mod
from cli_anything.verilator.core import sim as sim_mod
from cli_anything.verilator.core import wave as wave_mod
from cli_anything.verilator.core.session import Session
from cli_anything.verilator.utils.repl_skin import ReplSkin

_session: Session | None = None
_json_output: bool = False
_json_buffer: list[str] | None = None
_error_emitted: bool = False


def get_session() -> Session:
    global _session
    if _session is None:
        _session = Session()
    return _session


def emit(data: Any, message: str | None = None, skin: ReplSkin | None = None) -> None:
    """Output structured JSON when --json is set, otherwise formatted human text."""
    if _json_output:
        payload = json.dumps(data, indent=2, default=str)
        if _json_buffer is not None:
            _json_buffer.append(payload)
        else:
            click.echo(payload)
        return
    if message:
        if skin:
            skin.success(message)
        else:
            click.echo(f"✓ {message}")
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, (list, dict)) and len(str(v)) > 100:
                click.echo(f"  {k}: {json.dumps(v, default=str)}")
            else:
                click.echo(f"  {k}: {v}")
    elif isinstance(data, list):
        for item in data:
            click.echo(f"  - {item}")
    elif data is not None:
        click.echo(str(data))


def _emit_error(exc: Exception) -> None:
    """Emit a structured error in JSON mode (or plain text) and exit nonzero."""
    global _error_emitted
    _error_emitted = True
    # Click exceptions carry the user-facing message (option names included) in
    # format_message() and their own exit code (2 for usage errors).
    message = exc.format_message() if isinstance(exc, click.ClickException) else str(exc)
    exit_code = getattr(exc, "exit_code", 1) or 1
    if _json_output:
        click.echo(json.dumps({
            "error": message,
            "type": type(exc).__name__,
        }, indent=2))
    else:
        click.echo(f"Error: {message}", err=True)
    sys.exit(exit_code)


def handle_errors(fn):
    """Decorator to format exceptions cleanly in both JSON and human modes."""
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            _emit_error(exc)

    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


@click.group(invoke_without_command=True)
@click.option("--json", "use_json", is_flag=True, help="Output machine-readable JSON for AI agents")
@click.option("--project", "-p", "project_path", default=None, help="Path to Verilator project JSON file")
@click.option("--dry-run", is_flag=True, default=False, help="Do not auto-save changes to disk")
@click.version_option(__version__, prog_name="cli-anything-verilator")
@click.pass_context
def cli(ctx: click.Context, use_json: bool, project_path: str | None, dry_run: bool) -> None:
    """Agent-native CLI harness for Verilator simulation, VCD waveform queries, coverage, and GTKWave."""
    global _json_output, _json_buffer, _error_emitted
    _json_output = use_json
    _error_emitted = False
    # Buffer JSON payloads until auto-save succeeds so persistence failures are
    # reported as structured errors without a preceding success payload.
    # Interactive REPL responses must stream per command, never wait for exit.
    _json_buffer = (
        []
        if (use_json and ctx.invoked_subcommand is not None and ctx.invoked_subcommand != "repl")
        else None
    )
    session = get_session()

    if project_path:
        p = Path(project_path).expanduser()
        if p.is_file():
            try:
                session.open_project(str(p))
            except Exception as exc:
                _emit_error(exc)
        else:
            session.project_path = str(p.resolve())

    # Close callbacks run LIFO: register the flush first so auto-save runs before
    # any buffered success payload is emitted.
    @ctx.call_on_close
    def _flush_json_buffer() -> None:
        if _error_emitted or not _json_buffer:
            return
        for payload in _json_buffer:
            click.echo(payload)

    @ctx.call_on_close
    def _auto_save() -> None:
        if dry_run:
            return
        if session.project_path and session.is_open and session.modified:
            try:
                session.save_project(session.project_path)
            except Exception as exc:
                _emit_error(exc)

    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


# ── Project Command Group ─────────────────────────────────────────────


@cli.group()
def project() -> None:
    """Manage Verilator project files, RTL sources, defines, and filelists."""


@project.command("new")
@click.option("--name", "-n", default="soc_tb", help="Project name")
@click.option("--top", "-t", "top_module", default="top", help="Top-level SystemVerilog module name")
@click.option("--work-dir", "-w", default="obj_dir", help="Verilator build directory (--Mdir)")
@click.option("--trace-format", type=click.Choice(["vcd", "fst"]), default="vcd", help="Waveform format")
@click.option("--output", "-o", "output_path", default=None, help="Output project JSON path")
@handle_errors
def project_new(name: str, top_module: str, work_dir: str, trace_format: str, output_path: str | None) -> None:
    """Create a new Verilator verification project."""
    session = get_session()
    target = output_path or session.project_path
    res = proj_mod.create_project(
        session,
        name=name,
        top_module=top_module,
        work_dir=work_dir,
        trace_format=trace_format,
        output_path=target,
    )
    emit(res, f"Created project '{name}' (top: {top_module})")


@project.command("open")
@click.argument("path")
@handle_errors
def project_open(path: str) -> None:
    """Open an existing Verilator project JSON."""
    session = get_session()
    session.open_project(path)
    emit(proj_mod.get_project_info(session), f"Opened project: {path}")


@project.command("save")
@click.argument("path", required=False)
@handle_errors
def project_save(path: str | None) -> None:
    """Save the current project state to JSON."""
    session = get_session()
    saved = session.save_project(path)
    emit({"path": saved}, f"Saved project: {saved}")


@project.command("info")
@handle_errors
def project_info() -> None:
    """Display project configuration, RTL sources, and build status."""
    emit(proj_mod.get_project_info(get_session()), "Project configuration")


@project.command("add-source")
@click.argument("files", nargs=-1, required=True)
@handle_errors
def project_add_source(files: tuple[str, ...]) -> None:
    """Add RTL (.sv/.v) or C++ testbench files to the project."""
    res = proj_mod.add_sources(get_session(), list(files))
    emit(res, f"Added {len(res['added'])} source file(s)")


@project.command("remove-source")
@click.argument("target")
@handle_errors
def project_remove_source(target: str) -> None:
    """Remove a source file from the project."""
    res = proj_mod.remove_source(get_session(), target)
    emit(res, f"Removed {len(res['removed'])} source file(s)")


@project.command("add-incdir")
@click.argument("dirs", nargs=-1, required=True)
@handle_errors
def project_add_incdir(dirs: tuple[str, ...]) -> None:
    """Add +incdir+ search directories."""
    res = proj_mod.add_include_dirs(get_session(), list(dirs))
    emit(res, f"Added {len(res['added'])} include dir(s)")


@project.command("set-define")
@click.argument("key")
@click.option("--value", "-v", default="1", help="Macro value")
@handle_errors
def project_set_define(key: str, value: str) -> None:
    """Set a preprocessor +define+KEY=VALUE macro."""
    res = proj_mod.set_define(get_session(), key, value)
    emit(res, f"Set define {key}={value}")


@project.command("set-param")
@click.argument("key")
@click.argument("value")
@handle_errors
def project_set_param(key: str, value: str) -> None:
    """Override a top-level Verilog parameter (-GKEY=VALUE)."""
    res = proj_mod.set_parameter(get_session(), key, value)
    emit(res, f"Set parameter {key}={value}")


@project.command("set-top")
@click.argument("top_module")
@handle_errors
def project_set_top(top_module: str) -> None:
    """Change the top-level module name."""
    res = proj_mod.set_top_module(get_session(), top_module)
    emit(res, f"Set top module to '{top_module}'")


@project.command("trace-config")
@click.option("--enable/--disable", default=None, help="Enable or disable waveform tracing")
@click.option("--format", "-f", "fmt", type=click.Choice(["vcd", "fst"]), default=None)
@click.option("--file", "trace_file", default=None, help="Output waveform filename")
@click.option("--depth", default=None, type=int, help="Trace hierarchy depth")
@handle_errors
def project_trace_config(
    enable: bool | None, fmt: str | None, trace_file: str | None, depth: int | None
) -> None:
    """Configure VCD/FST waveform tracing options (unspecified options are unchanged)."""
    res = proj_mod.configure_trace(get_session(), enabled=enable, fmt=fmt, trace_file=trace_file, depth=depth)
    emit(res, f"Updated trace config (enabled={res['enabled']}, format={res['format']})")


@project.command("coverage-config")
@click.option("--enable/--disable", default=None, help="Enable or disable Verilator coverage")
@click.option("--mode", type=click.Choice(["all", "line", "toggle", "user"]), default=None)
@click.option("--dat-file", default=None, help="Coverage output .dat filename")
@handle_errors
def project_coverage_config(enable: bool | None, mode: str | None, dat_file: str | None) -> None:
    """Configure coverage collection (unspecified options are unchanged)."""
    res = proj_mod.configure_coverage(get_session(), enabled=enable, mode=mode, dat_file=dat_file)
    emit(res, f"Updated coverage config (enabled={res['enabled']}, mode={res['mode']})")


@project.command("filelist")
@click.option("--output", "-o", "output_path", default=None, help="Write .f filelist to path")
@handle_errors
def project_filelist(output_path: str | None) -> None:
    """Generate a standard EDA .f filelist from the current project."""
    res = proj_mod.generate_filelist(get_session(), output_path=output_path)
    emit(res, "Generated EDA filelist")


@project.command("add-waiver")
@click.argument("waiver_path")
@handle_errors
def project_add_waiver(waiver_path: str) -> None:
    """Attach an existing .vlt waiver file to the project."""
    res = proj_mod.add_waiver_file(get_session(), waiver_path)
    emit(res, f"Attached waiver file: {res['added']}")


@project.command("waive-rule")
@click.option("--file", "-f", "waiver_path", default="waiver.vlt", help="Target .vlt waiver file")
@click.option("--rule", "-r", required=True, help="Verilator lint rule name (e.g. UNUSEDSIGNAL, DECLFILENAME)")
@click.option("--glob", "-g", "file_glob", default="*", help="Source file glob pattern")
@click.option("--lines", "-l", default=None, help="Line or line range (e.g. 10-20)")
@click.option("--match", "-m", default=None, help="Message match pattern")
@click.option("--attach/--no-attach", default=True, help="Automatically attach .vlt to project")
@handle_errors
def project_waive_rule(
    waiver_path: str,
    rule: str,
    file_glob: str,
    lines: str | None,
    match: str | None,
    attach: bool,
) -> None:
    """Append a lint_off rule to a .vlt waiver file and attach it to the project."""
    res = proj_mod.append_waiver_rule(
        get_session(),
        waiver_path=waiver_path,
        rule=rule,
        file_glob=file_glob,
        lines=lines,
        match=match,
        attach=attach,
    )
    emit(res, f"Added waiver rule: {res['rule_added']}")


# ── Lint & Simulation Command Group ───────────────────────────────────


@cli.group()
def sim() -> None:
    """Run Verilator lint, compile simulation binaries, and execute testbenches."""


@sim.command("version")
@handle_errors
def sim_version() -> None:
    """Check installed Verilator backend version."""
    res = sim_mod.get_verilator_version()
    emit(res, res["raw"])


@sim.command("lint")
@click.option("--wall/--no-wall", default=True, help="Enable -Wall lint warnings")
@click.option("--flag", "-F", "extra_flags", multiple=True, help="Extra flags passed to verilator")
@handle_errors
def sim_lint(wall: bool, extra_flags: tuple[str, ...]) -> None:
    """Run verilator --lint-only and return structured file/line diagnostics."""
    res = sim_mod.run_lint(get_session(), wall=wall, extra_flags=list(extra_flags))
    status = "PASSED" if res["passed"] else "FAILED"
    emit(res, f"Lint {status} ({res['error_count']} errors, {res['warning_count']} warnings)")
    if not res["passed"]:
        sys.exit(1)


@sim.command("gen-waiver")
@click.option("--output", "-o", "output_vlt", default="waiver.vlt", help="Output .vlt waiver file path")
@click.option("--activate/--keep-commented", default=True, help="Uncomment generated lint_off rules")
@click.option("--attach/--no-attach", default=False, help="Attach generated .vlt to active project")
@handle_errors
def sim_gen_waiver(output_vlt: str, activate: bool, attach: bool) -> None:
    """Auto-generate a .vlt waiver file from current warnings via verilator --waiver-output."""
    res = sim_mod.generate_lint_waiver(
        get_session(),
        output_vlt=output_vlt,
        activate_suggestions=activate,
        attach=attach,
    )
    emit(res, f"Generated waiver file: {res['waiver_file']} ({res['rule_count']} rule(s))")


@sim.command("stats")
@handle_errors
def sim_stats() -> None:
    """Run verilator --stats --stats-vars and report hardware signal bits, AST node counts, and memory."""
    res = sim_mod.collect_design_stats(get_session())
    emit(
        res,
        f"Stats for '{res['top_module']}': {res['total_user_signals']} signals ({res['total_user_signal_bits']} bits), peak mem {res['peak_memory_mb']} MB",
    )


# ── Elaborated AST & Testbench Scaffold Command Group ─────────────────


@cli.group()
def ast() -> None:
    """Elaborated AST structural analysis (modules, resolved port widths, driver/load tracing, TB generation)."""


@ast.command("modules")
@handle_errors
def ast_modules() -> None:
    """List all elaborated modules, instance cells, and resolved parameters from verilator --json-only."""
    res = ast_mod.list_ast_modules(get_session())
    emit(res, f"Elaborated {res['module_count']} module(s) from AST")


@ast.command("ports")
@click.option("--module", "-m", "module_name", default=None, help="Module name (defaults to top module)")
@handle_errors
def ast_ports(module_name: str | None) -> None:
    """Extract module ports, internal signals, and evaluated parameter widths from AST."""
    res = ast_mod.list_module_ports(get_session(), module_name=module_name)
    emit(res, f"Module '{res['module']}': {res['port_count']} port(s), {res['internal_signal_count']} internal signal(s)")


@ast.command("trace")
@click.option("--signal", "-s", "signal_name", required=True, help="Signal or port name to trace")
@click.option("--module", "-m", "module_name", default=None, help="Optional module filter")
@handle_errors
def ast_trace(signal_name: str, module_name: str | None) -> None:
    """Trace all AST driver statements (fan-in) and load references (fan-out) for a signal."""
    res = ast_mod.trace_signal_drivers_and_loads(get_session(), signal_name=signal_name, module_name=module_name)
    emit(res, f"Signal '{signal_name}': {res['driver_count']} driver(s), {res['load_count']} load(s)")


@ast.command("tbgen")
@click.option("--module", "-m", "module_name", default=None, help="DUT module name (defaults to top module)")
@click.option("--output", "-o", "output_path", default=None, help="Write generated SystemVerilog testbench to file")
@click.option("--vcd", "vcd_name", default=None, help="Waveform dumpfile name inside generated TB (defaults to project trace file)")
@handle_errors
def ast_tbgen(module_name: str | None, output_path: str | None, vcd_name: str | None) -> None:
    """Generate a zero-hallucination SystemVerilog testbench scaffold from elaborated AST ports."""
    res = ast_mod.generate_testbench_scaffold(
        get_session(),
        module_name=module_name,
        output_path=output_path,
        vcd_name=vcd_name,
    )
    emit(res, f"Generated testbench '{res['tb_module']}' for DUT '{res['dut_module']}' ({res['port_count']} ports)")


@sim.command("build")
@click.option("--jobs", "-j", default=4, type=int, help="Parallel build jobs")
@click.option("--clean", is_flag=True, help="Clean work_dir before building")
@click.option("--flag", "-F", "extra_flags", multiple=True, help="Extra flags passed to verilator")
@handle_errors
def sim_build(jobs: int, clean: bool, extra_flags: tuple[str, ...]) -> None:
    """Compile RTL/testbench into an executable binary via verilator --binary."""
    res = sim_mod.build_simulation(get_session(), jobs=jobs, extra_flags=list(extra_flags), clean=clean)
    if not res["success"]:
        emit(res)
        sys.exit(1)
    emit(res, f"Built simulation binary: {res['binary']} ({res['elapsed_sec']}s)")


@sim.command("run")
@click.option("--plusarg", "-P", "plusargs", multiple=True, help="Simulation +plusargs")
@click.option("--seed", type=int, default=None, help="Random seed (+verilator+seed+N)")
@click.option("--timeout", default=120, type=int, help="Simulation timeout in seconds")
@click.option("--cwd", default=None, help="Working directory for simulation run")
@handle_errors
def sim_run(plusargs: tuple[str, ...], seed: int | None, timeout: int, cwd: str | None) -> None:
    """Execute the compiled simulation binary and extract pass/fail & assertion status."""
    res = sim_mod.run_simulation(
        get_session(),
        plusargs=list(plusargs),
        seed=seed,
        timeout_sec=timeout,
        cwd=cwd,
    )
    status = "PASSED" if res["passed"] else "FAILED"
    emit(res, f"Simulation {status} in {res['elapsed_sec']}s (failures: {res['failure_count']})")
    if not res["passed"]:
        sys.exit(1)


# ── Waveform (nWave-like Headless Query) Command Group ────────────────


@cli.group()
def wave() -> None:
    """Headless VCD waveform inspection (hierarchy, time-window slice, condition search, X-check)."""


def _resolve_vcd_path(vcd_file: str | None) -> str:
    if vcd_file:
        return vcd_file
    session = get_session()
    if session.is_open:
        state = session.require_open()
        # Another live session may have overwritten the artifacts since the run
        session._invalidate_stale_sim_artifacts()
        last_sim = state.get("last_sim") or {}
        if last_sim.get("trace_file"):
            return last_sim["trace_file"]
        if last_sim.get("trace_invalidated"):
            raise ValueError(
                "The restored simulation's waveform was replaced by a later run and its reference "
                "invalidated. Pass --vcd <file.vcd> explicitly or re-run 'sim run'."
            )
        if last_sim:
            raise ValueError(
                "The last simulation run produced no waveform artifact. "
                "Pass --vcd <file.vcd> explicitly or re-run 'sim run'."
            )
        return state.get("trace", {}).get("file", "sim.vcd")
    raise ValueError("Specify --vcd <file.vcd> or open a project with a trace file.")


@wave.command("hier")
@click.option("--vcd", "-v", "vcd_file", default=None, help="Path to VCD file")
@click.option("--scope", "-s", default=None, help="Filter by scope prefix (e.g. top.dut)")
@click.option("--pattern", "-p", default="*", help="Glob pattern for signal names (e.g. *axi*)")
@handle_errors
def wave_hier(vcd_file: str | None, scope: str | None, pattern: str) -> None:
    """List scopes, signals, and bit widths inside a VCD waveform."""
    vcd = _resolve_vcd_path(vcd_file)
    res = wave_mod.list_hierarchy(vcd, scope_prefix=scope, pattern=pattern)
    emit(res, f"Found {res['signal_count']} signal(s) in {res['vcd_file']} [{res['start_time']}..{res['end_time']} {res['timescale']}]")


@wave.command("slice")
@click.option("--vcd", "-v", "vcd_file", default=None, help="Path to VCD file")
@click.option("--signal", "-s", "signals", multiple=True, required=True, help="Signal path or name (repeatable or comma-separated)")
@click.option("--from", "start_time", type=int, default=None, help="Start timestamp")
@click.option("--to", "end_time", type=int, default=None, help="End timestamp")
@click.option("--radix", type=click.Choice(["hex", "bin", "dec", "raw"]), default="hex")
@click.option("--limit", type=int, default=1000, help="Max transition samples to return")
@handle_errors
def wave_slice(vcd_file: str | None, signals: tuple[str, ...], start_time: int | None, end_time: int | None, radix: str, limit: int) -> None:
    """Extract signal values and transitions across a time window [from, to]."""
    vcd = _resolve_vcd_path(vcd_file)
    flat_signals: list[str] = []
    for item in signals:
        flat_signals.extend(s.strip() for s in item.split(",") if s.strip())
    res = wave_mod.query_slice(
        vcd, flat_signals, start_time=start_time, end_time=end_time, radix=radix, max_samples=limit
    )
    suffix = " (truncated)" if res.get("truncated") else ""
    emit(res, f"Extracted {res['sample_count']} transition sample(s){suffix}")


@wave.command("find")
@click.option("--vcd", "-v", "vcd_file", default=None, help="Path to VCD file")
@click.option("--cond", "-c", "conditions", multiple=True, required=True, help="Condition like 'awvalid==1' or 'state==0x3' (repeatable)")
@click.option("--from", "start_time", type=int, default=None, help="Start timestamp")
@click.option("--to", "end_time", type=int, default=None, help="End timestamp")
@click.option("--limit", type=int, default=50, help="Max matching timestamps to return")
@handle_errors
def wave_find(vcd_file: str | None, conditions: tuple[str, ...], start_time: int | None, end_time: int | None, limit: int) -> None:
    """Search timestamps where all signal conditions hold (like nWave Search By Value)."""
    vcd = _resolve_vcd_path(vcd_file)
    res = wave_mod.find_condition(vcd, list(conditions), start_time=start_time, end_time=end_time, max_matches=limit)
    emit(res, f"Found {res['match_count']} matching timestamp(s)")


@wave.command("check-x")
@click.option("--vcd", "-v", "vcd_file", default=None, help="Path to VCD file")
@click.option("--at", "timestamp", type=int, default=None, help="Timestamp to inspect (defaults to end of simulation)")
@click.option("--scope", "-s", default=None, help="Scope prefix filter")
@handle_errors
def wave_check_x(vcd_file: str | None, timestamp: int | None, scope: str | None) -> None:
    """Scan signals for unknown X/Z states at a specific timestamp."""
    vcd = _resolve_vcd_path(vcd_file)
    res = wave_mod.check_x_states(vcd, timestamp=timestamp, scope_prefix=scope)
    emit(res, f"Scanned for X/Z at t={res['timestamp']}: {res['x_signal_count']} signal(s) with X/Z")


# ── Coverage Command Group ────────────────────────────────────────────


@cli.group()
def cov() -> None:
    """Analyze Verilator coverage.dat metrics, uncovered holes, and source annotations."""


def _resolve_cov_path(dat_file: str | None) -> str:
    if dat_file:
        return dat_file
    session = get_session()
    if session.is_open:
        state = session.require_open()
        session._invalidate_stale_sim_artifacts()
        last_sim = state.get("last_sim") or {}
        if last_sim.get("coverage_file"):
            return last_sim["coverage_file"]
        if last_sim.get("coverage_invalidated"):
            raise ValueError(
                "The restored simulation's coverage data was replaced by a later run and its reference "
                "invalidated. Pass --dat <file.dat> explicitly or re-run 'sim run'."
            )
        if last_sim:
            raise ValueError(
                "The last simulation run produced no coverage artifact. "
                "Pass --dat <file.dat> explicitly or re-run 'sim run'."
            )
        return state.get("coverage", {}).get("dat_file", "coverage.dat")
    return "coverage.dat"


@cov.command("summary")
@click.option("--dat", "-d", "dat_file", default=None, help="Path to coverage.dat")
@click.option("--min-count", default=1, type=int, help="Minimum hit count to consider covered")
@click.option("--module", "-m", "module_filter", default=None, help="Filter by hierarchy/file substring")
@handle_errors
def cov_summary(dat_file: str | None, min_count: int, module_filter: str | None) -> None:
    """Summarize total coverage percentage, breakdown by type, and uncovered holes."""
    dat = _resolve_cov_path(dat_file)
    res = cov_mod.summarize_coverage(dat, min_count=min_count, module_filter=module_filter)
    emit(res, f"Coverage: {res['coverage_pct']}% ({res['hit_points']}/{res['total_points']} points hit, {res['missed_points']} holes)")


@cov.command("annotate")
@click.option("--dat", "-d", "dat_file", default=None, help="Path to coverage.dat")
@click.option("--output-dir", "-o", required=True, help="Directory for annotated RTL sources")
@click.option("--min-count", default=1, type=int, help="Minimum hit count")
@handle_errors
def cov_annotate(dat_file: str | None, output_dir: str, min_count: int) -> None:
    """Run real verilator_coverage --annotate to generate line-annotated RTL files."""
    dat = _resolve_cov_path(dat_file)
    res = cov_mod.annotate_coverage(dat, output_dir=output_dir, min_count=min_count)
    if not res["success"]:
        emit(res)
        sys.exit(1)
    emit(res, f"Annotated {len(res['annotated_files'])} file(s) into {res['output_dir']}")


@cov.command("merge")
@click.option("--output", "-o", "output_dat", required=True, help="Output merged .dat file path")
@click.argument("input_files", nargs=-1, required=True)
@handle_errors
def cov_merge(output_dat: str, input_files: tuple[str, ...]) -> None:
    """Merge multiple regression coverage.dat files via verilator_coverage --write."""
    res = cov_mod.merge_coverage_files(list(input_files), output_dat=output_dat)
    emit(res, f"Merged {res['input_count']} file(s) into {res['output_dat']} (total coverage: {res['coverage_pct']}%)")


# ── GTKWave Session (.gtkw) Command Group ─────────────────────────────


@cli.group()
def gtkw() -> None:
    """Build GTKWave .gtkw savefiles with signal groups, colors, radixes, and markers."""


@gtkw.command("add-group")
@click.argument("name")
@click.option("--signal", "-s", "signals", multiple=True, required=True, help="Signal path to include in group")
@click.option("--radix", type=click.Choice(["hex", "bin", "dec", "signed", "ascii"]), default="hex")
@click.option("--color", type=click.Choice(["normal", "red", "orange", "yellow", "green", "blue", "indigo", "violet"]), default="normal")
@handle_errors
def gtkw_add_group(name: str, signals: tuple[str, ...], radix: str, color: str) -> None:
    """Add a signal group to the GTKWave debug view."""
    res = gtkw_mod.add_signal_group(get_session(), name, list(signals), radix=radix, color=color)
    emit(res, f"Added GTKWave group '{name}' ({len(signals)} signals)")


@gtkw.command("add-marker")
@click.argument("label")
@click.argument("timestamp", type=int)
@click.option("--slot", default="A", help="Marker letter slot (A-Z)")
@handle_errors
def gtkw_add_marker(label: str, timestamp: int, slot: str) -> None:
    """Place a named marker flag at a timestamp in the GTKWave view."""
    res = gtkw_mod.add_marker(get_session(), label=label, timestamp=timestamp, slot=slot)
    emit(res, f"Added marker {res['slot']} '{label}' at t={timestamp}")


@gtkw.command("set-window")
@click.argument("timestart", type=int)
@click.option("--zoom", type=float, default=-1.0, help="GTKWave zoom factor")
@handle_errors
def gtkw_set_window(timestart: int, zoom: float) -> None:
    """Set initial scroll timestamp and zoom level for GTKWave."""
    res = gtkw_mod.set_time_window(get_session(), timestart=timestart, zoom=zoom)
    emit(res, f"Set GTKWave window start={timestart}, zoom={zoom}")


@gtkw.command("export")
@click.argument("output_path")
@click.option("--dumpfile", "-d", default=None, help="Override VCD/FST dumpfile path")
@handle_errors
def gtkw_export(output_path: str, dumpfile: str | None) -> None:
    """Export a ready-to-open GTKWave .gtkw savefile."""
    res = gtkw_mod.export_gtkw_file(get_session(), output_path=output_path, dumpfile=dumpfile)
    emit(res, f"Exported GTKWave savefile: {res['gtkw_path']}")


# ── Session Command Group ─────────────────────────────────────────────


@cli.group()
def session() -> None:
    """Manage session state, undo/redo history, and status."""


@session.command("status")
@handle_errors
def session_status() -> None:
    """Show current session status and undo/redo depth."""
    emit(get_session().status(), "Session status")


@session.command("undo")
@handle_errors
def session_undo() -> None:
    """Undo the last project/session mutation."""
    res = get_session().undo()
    emit(res, f"Undid: {res.get('action')}" if res.get("undone") else "Nothing to undo")


@session.command("redo")
@handle_errors
def session_redo() -> None:
    """Redo the last undone project/session mutation."""
    res = get_session().redo()
    emit(res, f"Redid: {res.get('action')}" if res.get("redone") else "Nothing to redo")


@session.command("history")
@handle_errors
def session_history() -> None:
    """List session action history."""
    emit({"history": get_session().history()}, "Session history")


# ── Interactive REPL ──────────────────────────────────────────────────

REPL_HELP = {
    "new <name> [top]": "Create a new Verilator project",
    "open <path>": "Open an existing project JSON",
    "save [path]": "Save the active project JSON",
    "info": "Show current project configuration",
    "add-source <file...>": "Add SystemVerilog / Verilog source files",
    "lint": "Run verilator --lint-only",
    "build": "Compile simulation binary via verilator --binary",
    "run": "Execute compiled simulation binary",
    "hier [vcd]": "List scopes and signals in VCD waveform",
    "slice <sig1,sig2> [start] [end]": "Query VCD signal transitions in window",
    "find <cond...>": "Find timestamps matching signal==value",
    "check-x [timestamp]": "Scan VCD for unknown X/Z states",
    "cov [dat]": "Summarize coverage metrics and holes",
    "undo / redo / status": "Session state management",
    "quit / exit": "Leave interactive REPL",
}


def _repl_error(message: str, error_type: str, skin: ReplSkin) -> None:
    """Report a failed REPL command without terminating the session.

    In --json mode an agent awaiting a result needs a structured response on
    stdout; human mode keeps the styled stderr line.
    """
    if _json_output:
        click.echo(json.dumps({"error": message, "type": error_type}, indent=2))
    else:
        skin.error(message)


@cli.command()
def repl() -> None:
    """Start interactive REPL session."""
    sess = get_session()
    skin = ReplSkin("verilator", version=__version__)
    # In --json mode stdout must carry only JSON: no banner, no prompt, no goodbye,
    # and command lines are read without an interactive prompt.
    json_mode = _json_output
    pt_session = None if json_mode else skin.create_prompt_session()
    if not json_mode:
        skin.print_banner()

    while True:
        proj_label = sess.state.get("name", "") if sess.is_open and isinstance(sess.state, dict) else ""
        try:
            if json_mode:
                raw = sys.stdin.readline()
                if not raw:
                    raise EOFError
                line = raw.strip()
            else:
                line = skin.get_input(pt_session, project_name=proj_label, modified=sess.modified)
        except (EOFError, KeyboardInterrupt):
            if not json_mode:
                skin.print_goodbye()
            break

        if not line:
            continue
        if line in ("quit", "exit"):
            if not json_mode:
                skin.print_goodbye()
            break
        if line == "help":
            if json_mode:
                emit({"commands": REPL_HELP}, "REPL help")
            else:
                skin.help(REPL_HELP)
            continue

        try:
            parts = shlex.split(line)
            cmd, args = parts[0], parts[1:]
            if cmd == "new":
                name = args[0] if args else "soc_tb"
                top = args[1] if len(args) > 1 else "top"
                emit(proj_mod.create_project(sess, name=name, top_module=top), f"Created project '{name}'", skin=skin)
            elif cmd == "open":
                sess.open_project(args[0])
                emit(proj_mod.get_project_info(sess), f"Opened {args[0]}", skin=skin)
            elif cmd == "save":
                p = sess.save_project(args[0] if args else None)
                emit({"path": p}, f"Saved to {p}", skin=skin)
            elif cmd == "info":
                emit(proj_mod.get_project_info(sess), "Project info", skin=skin)
            elif cmd == "add-source":
                emit(proj_mod.add_sources(sess, args), "Added sources", skin=skin)
            elif cmd == "lint":
                emit(sim_mod.run_lint(sess), "Lint finished", skin=skin)
            elif cmd == "build":
                emit(sim_mod.build_simulation(sess), "Build finished", skin=skin)
            elif cmd == "run":
                emit(sim_mod.run_simulation(sess), "Simulation finished", skin=skin)
            elif cmd == "hier":
                vcd = _resolve_vcd_path(args[0] if args else None)
                emit(wave_mod.list_hierarchy(vcd), "VCD hierarchy", skin=skin)
            elif cmd == "slice":
                sigs = [s.strip() for s in args[0].split(",") if s.strip()]
                t0 = int(args[1]) if len(args) > 1 else None
                t1 = int(args[2]) if len(args) > 2 else None
                vcd = _resolve_vcd_path(None)
                emit(wave_mod.query_slice(vcd, sigs, start_time=t0, end_time=t1), "VCD slice", skin=skin)
            elif cmd == "find":
                vcd = _resolve_vcd_path(None)
                emit(wave_mod.find_condition(vcd, args), "Condition search", skin=skin)
            elif cmd == "check-x":
                t = int(args[0]) if args else None
                vcd = _resolve_vcd_path(None)
                emit(wave_mod.check_x_states(vcd, timestamp=t), "X/Z scan", skin=skin)
            elif cmd == "cov":
                dat = _resolve_cov_path(args[0] if args else None)
                emit(cov_mod.summarize_coverage(dat), "Coverage summary", skin=skin)
            elif cmd == "undo":
                emit(sess.undo(), "Undo", skin=skin)
            elif cmd == "redo":
                emit(sess.redo(), "Redo", skin=skin)
            elif cmd == "status":
                emit(sess.status(), "Session status", skin=skin)
            else:
                _repl_error(f"Unknown command: '{cmd}'. Type 'help' for available commands.", "UnknownCommand", skin)
        except Exception as exc:
            _repl_error(str(exc), type(exc).__name__, skin)


def main() -> None:
    """Entry point: emit structured JSON for click usage errors in --json mode."""
    global _json_output
    if "--json" in sys.argv[1:]:
        _json_output = True
    try:
        rv = cli.main(standalone_mode=False)
    except click.exceptions.Abort:
        sys.exit(1)
    except click.ClickException as exc:
        if _json_output:
            _emit_error(exc)
        else:
            # Keep click's usage block and hint for human callers
            exc.show()
            sys.exit(exc.exit_code or 1)
    except SystemExit:
        raise
    else:
        if isinstance(rv, int) and rv:
            sys.exit(rv)


if __name__ == "__main__":
    main()
