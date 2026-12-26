"""Verilator lint, compilation, and simulation execution engine."""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

from .project import invalidate_build
from .session import Session

# Verilator warning/error line pattern:
# %Warning-WIDTH: /path/to/file.sv:14:21: Operator ASSIGN expects 8 bits...
# %Error: /path/to/file.sv:22:5: syntax error...
_DIAG_RE = re.compile(
    r"^%(?P<severity>Error|Warning)(?:-(?P<code>[A-Z0-9_]+))?:\s*"
    r"(?:(?P<file>[^:\n]+):(?P<line>\d+):(?:(?P<col>\d+):)?\s*)?"
    r"(?P<message>.+)$"
)

# UVM / SystemVerilog assertion / $error / $fatal log patterns
_UVM_SUMMARY_ZERO_RE = re.compile(
    r"^\s*UVM_(?:ERROR|FATAL)(?:\s+reports)?\s*:\s*0\s*$",
    re.IGNORECASE,
)
# Informational UVM records (INFO/WARNING) are never failures; their message text
# must not be matched by the generic keyword alternatives.
_UVM_INFO_RE = re.compile(r"^\s*UVM_(?:INFO|WARNING)\b", re.IGNORECASE)

# Report-catcher statistics (demoted/caught reports) are intentional suppressions,
# not failures, regardless of their count.
_UVM_CATCHER_RE = re.compile(
    r"^\s*Number\s+of\s+(?:demoted|caught)\s+UVM_(?:INFO|WARNING|ERROR|FATAL)\s+reports\s*:\s*\d+\s*$",
    re.IGNORECASE,
)
# UVM severity is matched at the record header (line start), never inside arbitrary
# report message text (e.g. UVM_INFO mentioning UVM_ERROR). Zero-count summary rows
# are exempted by _UVM_SUMMARY_ZERO_RE before this pattern is applied.
# System-task names ($error/$fatal) are deliberately NOT matched: Verilator reports
# them as `%Error` diagnostics (and aborts), so matching the bare task name would
# only turn informational text such as "stop action set to $fatal" into a failure.
_SIM_FAIL_RE = re.compile(
    r"(?:^\s*UVM_(?:ERROR|FATAL)\b|%Error|ASSERTION FAILED|(?<!UVM_)\bERROR:)",
    re.IGNORECASE,
)
_TIME_RE = re.compile(r"(?:\[\s*(\d+)\s*\]|@\s*(\d+)\s*(?:ns|ps|fs|us)?|time[=:\s]+(\d+))", re.IGNORECASE)


def find_verilator() -> str:
    exe = shutil.which("verilator")
    if not exe:
        raise RuntimeError("Verilator executable not found in PATH. Install Verilator first.")
    return exe


def find_verilator_coverage() -> str:
    exe = shutil.which("verilator_coverage")
    if not exe:
        raise RuntimeError("verilator_coverage executable not found in PATH.")
    return exe


def get_verilator_version() -> dict[str, str]:
    exe = find_verilator()
    proc = _run_capture([exe, "--version"], check=True)
    raw = proc.stdout.strip()
    parts = raw.split()
    return {
        "executable": exe,
        "raw": raw,
        "version": parts[1] if len(parts) > 1 else raw,
        "date": parts[2] if len(parts) > 2 else "",
        "rev": parts[-1] if len(parts) > 3 else "",
    }


def parse_verilator_diagnostics(stderr_or_stdout: str) -> list[dict[str, Any]]:
    """Parse Verilator %Warning / %Error output into structured diagnostic records."""
    diagnostics: list[dict[str, Any]] = []
    for line in stderr_or_stdout.splitlines():
        m = _DIAG_RE.match(line.strip())
        if m:
            diagnostics.append({
                "severity": m.group("severity").lower(),
                "code": m.group("code") or ("ERROR" if m.group("severity") == "Error" else "WARNING"),
                "file": m.group("file"),
                "line": int(m.group("line")) if m.group("line") else None,
                "column": int(m.group("col")) if m.group("col") else None,
                "message": m.group("message").strip(),
            })
    return diagnostics


def _artifact_mtime_ns(path: Path | None) -> int | None:
    if path is None:
        return None
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def _artifact_signature(path: Path | None) -> list[int] | None:
    """Full freshness signature of an artifact: mtime, ctime, size and inode.

    A timestamp-preserving copy keeps mtime but changes ctime/size/inode, so a
    restored run must not accept a later file as its own artifact.
    """
    if path is None:
        return None
    try:
        st = path.stat()
    except OSError:
        return None
    return [st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino]


_DUMPFILE_RE = re.compile(r'\$dumpfile\s*\(\s*"((?:[^"\\]|\\.)*)"\s*\)')


def _unescape_sv_literal(raw: str) -> str:
    """Reverse `_sv_string_literal` escaping (`\\\\` -> `\\`, `\\"` -> `"`)."""
    out: list[str] = []
    i = 0
    while i < len(raw):
        ch = raw[i]
        if ch == "\\" and i + 1 < len(raw):
            out.append(raw[i + 1])
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _build_artifact_candidates(state: dict[str, Any]) -> dict[str, list[str]]:
    """Artifact paths the compiled sources write, learned at build time.

    A runtime `--file` / `--dat-file` retarget *before the first execution* must still
    discover what the compiled testbench writes, so these paths are kept as
    freshness-scan fallbacks instead of being learned only after a successful publish.
    """
    traces: list[str] = []
    for src in state.get("sources", []) or []:
        try:
            text = Path(str(src)).expanduser().read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in _DUMPFILE_RE.finditer(text):
            path = _unescape_sv_literal(m.group(1))
            if path and path not in traces:
                traces.append(path)
    # A testbench may pass a constant expression to $dumpfile (`localparam string DUMP
    # = "..."; $dumpfile(DUMP);`), so the configured trace path is retained as a
    # scan-only fallback just like the coverage dataset name.
    configured_trace = str(state.get("trace", {}).get("file", "") or "")
    if configured_trace and configured_trace not in traces:
        traces.append(configured_trace)
    coverage: list[str] = []
    configured = str(state.get("coverage", {}).get("dat_file", "") or "")
    if configured:
        coverage.append(configured)
    return {"trace": traces, "coverage": coverage}


def _kill_group(proc: subprocess.Popen) -> tuple[bytes, bytes]:
    """Terminate and reap a child's whole process group, returning what it printed."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        out_b, err_b = proc.communicate(timeout=5)
    except (subprocess.TimeoutExpired, ValueError, OSError):
        out_b, err_b = b"", b""
    return out_b or b"", err_b or b""


def _run_capture(
    cmd: list[str],
    *,
    cwd: str | None = None,
    timeout: int | None = None,
    check: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run a command, capturing bytes and decoding them tolerantly.

    Simulator and tool output may contain arbitrary bytes (e.g. `$write("%c", 8'hff)`
    for UART data); strict text decoding would raise UnicodeDecodeError before the
    return code or artifacts are analysed, losing the result of a successful run.

    The child runs in its own process group so a timeout can terminate descendants as
    well: a testbench may spawn external processes that would otherwise keep writing
    artifacts after the simulator itself was killed, contaminating later runs.
    """
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        out_b, err_b = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        out_b, err_b = _kill_group(proc)
        raise subprocess.TimeoutExpired(
            cmd,
            timeout or 0,
            output=out_b.decode("utf-8", errors="replace"),
            stderr=err_b.decode("utf-8", errors="replace"),
        ) from None
    except BaseException:
        # Ctrl-C and other interruptions must terminate the group as well: the child runs
        # in its own session, so it does not receive the terminal's SIGINT and would keep
        # running (and writing artifacts) after the CLI exits.
        _kill_group(proc)
        raise
    stdout = (out_b or b"").decode("utf-8", errors="replace")
    stderr = (err_b or b"").decode("utf-8", errors="replace")
    completed = subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)
    if check and completed.returncode != 0:
        raise subprocess.CalledProcessError(completed.returncode, cmd, stdout, stderr)
    return completed


def _build_common_args(state: dict[str, Any]) -> list[str]:
    args: list[str] = []
    for inc in state.get("include_dirs", []):
        args.append(f"+incdir+{inc}")
    for k, v in state.get("defines", {}).items():
        if v is None or v == "":
            args.append(f"+define+{k}")
        else:
            args.append(f"+define+{k}={v}")
    for k, v in state.get("parameters", {}).items():
        args.append(f"-G{k}={v}")
    for wv in state.get("waivers", []):
        args.append(wv)
    for src in state.get("sources", []):
        args.append(src)
    return args


def generate_lint_waiver(
    session: Session,
    output_vlt: str,
    activate_suggestions: bool = True,
    attach: bool = False,
) -> dict[str, Any]:
    """Run `verilator --lint-only -Wall --waiver-output <output_vlt>` and optionally uncomment rules."""
    state = session.require_open()
    if not state.get("sources"):
        raise ValueError("Project has no RTL source files.")

    exe = find_verilator()
    out_p = Path(output_vlt).expanduser().resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    work_dir = Path(state.get("work_dir", "obj_dir")).expanduser().resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    tmp_p = work_dir / f".tmp_waiver_{os.getpid()}_{out_p.name}"
    if tmp_p.is_file():
        tmp_p.unlink()

    cmd = [
        exe,
        "--lint-only",
        "--sv",
        "--timing",
        "-Wall",
        "-Wno-fatal",
        "--waiver-output",
        str(tmp_p),
        "--Mdir",
        str(work_dir),
    ]
    if state.get("top_module"):
        cmd.extend(["--top-module", state["top_module"]])
    for arg in _build_common_args(state):
        try:
            if Path(arg).expanduser().resolve() == out_p:
                continue
        except OSError:
            pass
        cmd.append(arg)

    prior_content = out_p.read_text(encoding="utf-8") if out_p.is_file() else None

    proc = _run_capture(cmd)
    if proc.returncode != 0 or not tmp_p.is_file():
        if tmp_p.is_file():
            tmp_p.unlink()
        raise RuntimeError(
            f"Verilator waiver generation failed (exit {proc.returncode}): {proc.stderr.strip()}"
        )

    # A failed generation must leave the session untouched: mirror any pre-existing
    # file and snapshot only once the new content is ready to be written.
    waiver_mirror = state.setdefault("_waiver_contents", {})
    if prior_content is not None:
        waiver_mirror[str(out_p)] = prior_content
    elif attach:
        # The file did not exist: record that so undo removes what we create
        waiver_mirror[str(out_p)] = None
    if prior_content is not None or attach:
        session.snapshot(f"generate_lint_waiver({out_p.name})")

    shutil.move(str(tmp_p), str(out_p))
    if out_p.is_file():
        generated_lines: list[str] = []
        for ln in out_p.read_text(encoding="utf-8").splitlines():
            stripped = ln.strip()
            if stripped.startswith("// lint_off") and activate_suggestions:
                generated_lines.append(stripped[3:].strip())
            else:
                generated_lines.append(ln)
        if prior_content is not None:
            # Keep every prior line verbatim (all directive types, original order) and
            # append only generated rules that are not already present, so user
            # directives such as `lint_on`/`coverage_off` are never dropped.
            prior_lines = prior_content.splitlines()
            if activate_suggestions:
                # A retained commented suggestion must not suppress its newly
                # activated form: uncomment it so the advertised workflow takes effect
                prior_lines = [
                    ln.strip()[3:].strip() if ln.strip().startswith("// lint_off") else ln
                    for ln in prior_lines
                ]
            existing = {ln.strip().lstrip("/ ").strip() for ln in prior_lines}
            additions = [
                ln
                for ln in generated_lines
                if ln.strip() and ln.strip().lstrip("/ ").strip() not in existing
            ]
            merged = prior_lines + ([""] + additions if additions else [])
            out_p.write_text("\n".join(merged) + "\n", encoding="utf-8")
        else:
            out_p.write_text("\n".join(generated_lines) + "\n", encoding="utf-8")

    rules: list[str] = []
    if out_p.is_file():
        for ln in out_p.read_text(encoding="utf-8").splitlines():
            stripped = ln.strip()
            if stripped.startswith("// lint_off"):
                rules.append(stripped[3:].strip())
            elif stripped.startswith("lint_off"):
                rules.append(stripped)
    rule_count = len(rules)

    # Keep the session's waiver mirror in sync so undo/redo cannot delete or
    # revert content the generator wrote.
    if out_p.is_file():
        state.setdefault("_waiver_contents", {})[str(out_p)] = out_p.read_text(encoding="utf-8")

    if attach and out_p.is_file():
        waivers = state.setdefault("waivers", [])
        if str(out_p) not in waivers:
            waivers.append(str(out_p))
    if out_p.is_file() and str(out_p) in state.get("waivers", []):
        # An attached waiver (new or regenerated) changes the verilator command line
        invalidate_build(state)

    return {
        "waiver_file": str(out_p) if out_p.is_file() else None,
        "rule_count": rule_count,
        "rules": rules,
        "activated": activate_suggestions,
        "attached": attach,
        "returncode": proc.returncode,
    }


def collect_design_stats(session: Session) -> dict[str, Any]:
    """Run `verilator --lint-only --stats --stats-vars` and parse hardware & AST complexity metrics."""
    state = session.require_open()
    if not state.get("sources"):
        raise ValueError("Project has no RTL source files.")

    exe = find_verilator()
    work_dir = Path(state.get("work_dir", "obj_dir")).expanduser().resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    top = state.get("top_module") or "top"

    cmd = [
        exe,
        "--lint-only",
        "--stats",
        "--stats-vars",
        "--sv",
        "--timing",
        "-Wno-fatal",
        "--Mdir",
        str(work_dir),
        "--top-module",
        top,
    ]
    cmd.extend(_build_common_args(state))
    stats_file = work_dir / f"V{top}__stats.txt"
    if stats_file.is_file():
        stats_file.unlink()

    proc = _run_capture(cmd)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Verilator stats collection failed (exit {proc.returncode}): {proc.stderr.strip()}"
        )

    if not stats_file.is_file():
        candidates = sorted(work_dir.glob("*__stats.txt"))
        if candidates:
            stats_file = candidates[0]
        else:
            raise RuntimeError(f"Verilator stats file was not generated in {work_dir}: {proc.stderr.strip()}")

    text = stats_file.read_text(encoding="utf-8", errors="replace")
    node_counts: dict[str, int] = {}
    vars_by_width: dict[int, int] = {}
    global_metrics: dict[str, int | float] = {}
    total_elapsed_sec = 0.0
    peak_memory_mb = 0.0

    for line in text.splitlines():
        s = line.strip()
        if s.startswith("Node count,"):
            # Example: Node count, ALWAYS    1    1
            after = s[len("Node count,"):].strip()
            parts = after.split()
            if len(parts) >= 2:
                node_type = parts[0]
                nums = [int(x) for x in parts[1:] if x.isdigit()]
                if nums:
                    node_counts[node_type] = nums[0]
        elif s.startswith("Vars, width"):
            # Example: Vars, width     8 wr_data    1    1    1
            after = s[len("Vars, width"):].strip()
            parts = after.split()
            if len(parts) >= 3 and parts[0].isdigit():
                w = int(parts[0])
                var_name = parts[1]
                if not var_name.startswith("__V"):
                    vars_by_width[w] = vars_by_width.get(w, 0) + 1
        elif s.startswith("Stage, Elapsed time (sec), TOTAL"):
            parts = s.split()
            try:
                total_elapsed_sec = float(parts[-1])
            except ValueError:
                pass
        elif s.startswith("Stage, Memory peak (MB),"):
            parts = s.split()
            try:
                peak_memory_mb = max(peak_memory_mb, float(parts[-1]))
            except ValueError:
                pass
        elif s.startswith("Input, Verilog"):
            parts = s.rsplit(None, 1)
            if len(parts) == 2 and parts[1].isdigit():
                global_metrics[parts[0].strip()] = int(parts[1])

    total_user_bits = sum(w * cnt for w, cnt in vars_by_width.items())
    return {
        "stats_file": str(stats_file),
        "top_module": top,
        "total_user_signals": sum(vars_by_width.values()),
        "total_user_signal_bits": total_user_bits,
        "signals_by_width": {str(k): v for k, v in sorted(vars_by_width.items())},
        "node_counts": node_counts,
        "global_metrics": global_metrics,
        "verilate_elapsed_sec": total_elapsed_sec,
        "peak_memory_mb": round(peak_memory_mb, 3),
    }


def run_lint(
    session: Session,
    wall: bool = True,
    extra_flags: list[str] | None = None,
) -> dict[str, Any]:
    """Run verilator --lint-only and return structured diagnostics."""
    state = session.require_open()
    if not state.get("sources"):
        raise ValueError("Project has no RTL/testbench source files. Use 'project add-source' first.")

    exe = find_verilator()
    cmd = [exe, "--lint-only", "--sv", "--timing", "-Wno-fatal"]
    if wall:
        cmd.append("-Wall")
    if state.get("top_module"):
        cmd.extend(["--top-module", state["top_module"]])
    if extra_flags:
        cmd.extend(extra_flags)
    cmd.extend(_build_common_args(state))

    proc = _run_capture(cmd)
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    diags = parse_verilator_diagnostics(combined)
    errors = [d for d in diags if d["severity"] == "error"]
    warnings = [d for d in diags if d["severity"] == "warning"]

    return {
        "passed": proc.returncode == 0 and len(errors) == 0,
        "returncode": proc.returncode,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "diagnostics": diags,
        "command": cmd,
    }


def build_simulation(
    session: Session,
    jobs: int = 4,
    extra_flags: list[str] | None = None,
    clean: bool = False,
) -> dict[str, Any]:
    """Compile SystemVerilog design/testbench into an executable binary via verilator --binary."""
    state = session.require_open()
    if not state.get("sources"):
        raise ValueError("Project has no source files to build.")

    exe = find_verilator()
    work_dir = Path(state.get("work_dir", "obj_dir")).expanduser().resolve()
    if clean and work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    top = state["top_module"]
    binary_path = work_dir / f"V{top}"
    if binary_path.is_file():
        try:
            binary_path.unlink()
        except OSError:
            pass

    cmd = [
        exe,
        "--binary",
        "--sv",
        "-j",
        str(jobs),
        "--Mdir",
        str(work_dir),
        "--top-module",
        top,
    ]
    cmd.extend(state.get("verilator_flags", ["--timing", "--assert", "-Wall", "-Wno-fatal"]))

    # Waveform trace flags
    trace_cfg = state.get("trace", {})
    if trace_cfg.get("enabled", True):
        if trace_cfg.get("format") == "fst":
            cmd.append("--trace-fst")
        else:
            cmd.append("--trace")
        if trace_cfg.get("depth"):
            cmd.extend(["--trace-depth", str(trace_cfg["depth"])])
        cmd.append("--trace-structs")

    # Coverage flags
    cov_cfg = state.get("coverage", {})
    if cov_cfg.get("enabled", False):
        mode = cov_cfg.get("mode", "all")
        if mode == "all":
            cmd.append("--coverage")
        elif mode == "line":
            cmd.append("--coverage-line")
        elif mode == "toggle":
            cmd.append("--coverage-toggle")
        elif mode == "user":
            cmd.append("--coverage-user")

    if extra_flags:
        cmd.extend(extra_flags)
    cmd.extend(_build_common_args(state))

    t0 = time.monotonic()
    proc = _run_capture(cmd)
    elapsed = round(time.monotonic() - t0, 3)

    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    diags = parse_verilator_diagnostics(combined)
    build_ok = proc.returncode == 0 and binary_path.is_file()
    if not build_ok and binary_path.is_file():
        try:
            binary_path.unlink()
        except OSError:
            pass

    result = {
        "success": build_ok,
        "returncode": proc.returncode,
        "binary": str(binary_path) if build_ok else None,
        "work_dir": str(work_dir),
        "elapsed_sec": elapsed,
        "diagnostics": diags,
        "command": cmd,
        "stderr": proc.stderr.strip() if proc.returncode != 0 else "",
    }
    bin_mtime_ns = None
    bin_signature: list[int] | None = None
    if build_ok:
        bin_mtime_ns = _artifact_mtime_ns(binary_path)
        bin_signature = _artifact_signature(binary_path)

    session.snapshot(f"build({top})")
    state["last_build"] = {
        "success": result["success"],
        "binary": result["binary"],
        "binary_mtime_ns": bin_mtime_ns,
        # A fuller identity (mtime, ctime, size, inode) so a timestamp-preserving
        # replacement — e.g. a build-cache restore — is not accepted as this build.
        "binary_signature": bin_signature,
        "elapsed_sec": elapsed,
        # What the compiled sources write, so a retarget before the first run can still
        # discover the artifacts (scan-only fallbacks).
        "artifact_candidates": _build_artifact_candidates(state),
    }
    return result


def run_simulation(
    session: Session,
    plusargs: list[str] | None = None,
    seed: int | None = None,
    timeout_sec: int = 120,
    cwd: str | None = None,
) -> dict[str, Any]:
    """Run the compiled Verilator simulation binary and extract pass/fail, assertions, and artifacts."""
    state = session.require_open()
    last_build = state.get("last_build")
    if isinstance(last_build, dict):
        if last_build.get("success") is False:
            raise RuntimeError(
                "Last simulation build failed. Fix compilation errors and run 'sim build' before running."
            )
        if last_build.get("stale"):
            raise RuntimeError(
                "Project compile inputs changed since the last build. Run 'sim build' before running."
            )

    work_dir = Path(state.get("work_dir", "obj_dir")).expanduser().resolve()
    top = state["top_module"]
    binary_path = work_dir / f"V{top}"
    # Prefer the recorded successful-build artifact (absolute path) so reopening a
    # saved project from another working directory still runs the correct binary
    # instead of a same-named executable under the caller's relative work_dir.
    if isinstance(last_build, dict) and last_build.get("success") and last_build.get("binary"):
        recorded_binary = Path(last_build["binary"]).expanduser()
        if recorded_binary.is_file():
            binary_path = recorded_binary

    if not binary_path.is_file():
        raise FileNotFoundError(
            f"Compiled simulation binary not found at {binary_path}. Run 'sim build' first."
        )

    if isinstance(last_build, dict):
        recorded_sig = last_build.get("binary_signature")
        recorded_mtime = last_build.get("binary_mtime_ns")
        if recorded_sig is not None or recorded_mtime is not None:
            try:
                bin_st = binary_path.stat()
                cur_sig: list[int] | None = [
                    bin_st.st_mtime_ns,
                    bin_st.st_ctime_ns,
                    bin_st.st_size,
                    bin_st.st_ino,
                ]
                cur_mtime: int | None = bin_st.st_mtime_ns
            except OSError:
                cur_sig = None
                cur_mtime = None
            # The full signature decides: a timestamp-preserving replacement keeps mtime
            # but changes ctime, size or inode. Older build records fall back to mtime.
            if recorded_sig is not None:
                mismatch = cur_sig is None or list(recorded_sig) != cur_sig
            else:
                mismatch = cur_mtime != recorded_mtime
            if mismatch:
                raise RuntimeError(
                    f"Simulation binary '{binary_path}' does not match the active project state (overwritten by another build). Run 'sim build' first."
                )

    cmd = [str(binary_path)]
    if seed is not None:
        cmd.append(f"+verilator+seed+{seed}")
    if plusargs:
        for arg in plusargs:
            cmd.append(arg if arg.startswith("+") else f"+{arg}")

    run_dir = Path(cwd).expanduser().resolve() if cwd else Path.cwd()
    run_dir.mkdir(parents=True, exist_ok=True)

    trace_enabled = bool(state.get("trace", {}).get("enabled", True))
    cov_enabled = bool(state.get("coverage", {}).get("enabled", False))

    trace_cfg_p = Path(state.get("trace", {}).get("file", "sim.vcd")).expanduser()
    trace_target = trace_cfg_p.resolve() if trace_cfg_p.is_absolute() else (run_dir / trace_cfg_p).resolve()
    trace_fmt = state.get("trace", {}).get("format", "vcd")
    default_trace = (run_dir / f"sim.{trace_fmt}").resolve()

    cov_cfg_p = Path(state.get("coverage", {}).get("dat_file", "coverage.dat")).expanduser()
    cov_target = cov_cfg_p.resolve() if cov_cfg_p.is_absolute() else (run_dir / cov_cfg_p).resolve()
    default_cov = (run_dir / "coverage.dat").resolve()

    last_sim_state = state.get("last_sim") or {}
    try:
        prev_cwd = last_sim_state.get("trace_emitted_cwd")
        same_cwd = prev_cwd is not None and Path(prev_cwd).expanduser().resolve() == run_dir
    except OSError:
        same_cwd = False

    # Emission provenance belongs to the binary that produced it: after a rebuild the
    # compiled $dumpfile path may differ, so an older build's paths must never be
    # purged or scanned for this build (this run would not recreate those files).
    last_build_state = state.get("last_build")
    build_sig: str | None = None
    if isinstance(last_build_state, dict) and last_build_state.get("binary"):
        build_sig = f"{last_build_state.get('binary')}:{last_build_state.get('binary_mtime_ns')}"
    same_build = bool(build_sig) and last_sim_state.get("trace_emitted_build") == build_sig

    # Runtime invocation identity is recorded with each emission so a later run can tell
    # which command line produced it. Nothing is deleted on that basis: a testbench may
    # pick artifact names from runtime data, so matching build, cwd and invocation still
    # does not prove an earlier path will be recreated.
    invocation_sig = f"seed={seed!r};plusargs={list(plusargs or [])!r}"

    # Coverage emission provenance mirrors the trace side; historical datasets are never
    # purged (a previous run's dataset is an input for `cov merge`).
    cov_prev_build = last_sim_state.get("cov_emitted_build")
    cov_prev_cwd = last_sim_state.get("cov_emitted_cwd")
    cov_same_build = bool(build_sig) and cov_prev_build == build_sig
    try:
        # Directory ancestry proves nothing: a child `--cwd` dataset is not recreated by a
        # run in its parent, so historical coverage paths need an exact cwd match.
        cov_same_cwd = cov_prev_cwd is not None and Path(str(cov_prev_cwd)).expanduser().resolve() == run_dir
    except OSError:
        cov_same_cwd = False

    def _preserved_provenance() -> dict[str, Any]:
        """Carry emission provenance forward when this run produced no usable output."""
        if not (trace_enabled and same_build):
            return {}
        carried: dict[str, Any] = {"trace_emitted_build": build_sig}
        for key in (
            "trace_emitted_path",
            "trace_emitted_dir",
            "trace_emitted_cwd",
            "trace_emitted_rel",
            "trace_emitted_invocation",
        ):
            val = last_sim_state.get(key)
            if val is not None:
                carried[key] = val
        return carried

    def _preserved_cov_provenance() -> dict[str, Any]:
        """Carry coverage emission provenance forward when this run produced no dataset."""
        if not (cov_enabled and cov_same_build):
            return {}
        carried: dict[str, Any] = {"cov_emitted_build": build_sig}
        for key in (
            "cov_emitted_path",
            "cov_emitted_cwd",
            "cov_emitted_rel",
            "cov_emitted_invocation",
        ):
            val = last_sim_state.get(key)
            if val is not None:
                carried[key] = val
        return carried

    def _previous_dir_scannable(candidate: Path) -> bool:
        """Freshness *scans* may cover this build's emission directories in any `--cwd`.

        Scanning is read-only until a file proves freshly written by this run, so an
        absolute `$dumpfile` stays reconcilable after a `--cwd` change. An older
        build's directories are never scanned: its binary is not the one running.
        """
        return same_build and (same_cwd or candidate.is_absolute())

    # Relative emission provenance is rebased into the current run directory: the
    # compiled binary writes the same relative path in any --cwd, and the rebased
    # path lies inside this run's directory, so touching it cannot affect another run.
    prev_rel = last_sim_state.get("trace_emitted_rel") if same_build else None
    rebased_emitted: Path | None = None
    if prev_rel:
        try:
            # `..` components are preserved: the compiled relative path may point outside
            # the run directory, and rebasing it stays scan-only.
            rebased_emitted = (run_dir / str(prev_rel)).resolve()
        except OSError:
            rebased_emitted = None

    prev_emitted_p: Path | None = None
    if trace_enabled:
        prev_emitted_raw = last_sim_state.get("trace_emitted_path")
        if prev_emitted_raw:
            try:
                prev_emitted_p = Path(prev_emitted_raw).expanduser().resolve()
            except OSError:
                prev_emitted_p = None
        # Nothing is ever deleted before a run: a testbench may pick artifact names from
        # runtime data (counters, input files, plusargs), so no combination of build,
        # cwd, invocation and recorded path proves this execution recreates an earlier
        # file. Freshness signatures alone decide what this run produced.
        if rebased_emitted is not None:
            rebased_emitted.parent.mkdir(parents=True, exist_ok=True)
        # The scaffold's $dumpfile may point below the run directory; that parent
        # must exist before the simulator starts (relocation happens afterwards).
        trace_target.parent.mkdir(parents=True, exist_ok=True)
    # Build-time artifact paths (from the compiled sources) are scan-only fallbacks, so a
    # `--file` / `--dat-file` retarget before the first execution still finds what the
    # compiled testbench writes.
    build_candidates = (
        last_build.get("artifact_candidates") if isinstance(last_build, dict) else None
    ) or {}
    build_trace_cands: list[Path] = []
    for raw in build_candidates.get("trace", []) or []:
        try:
            cand = Path(str(raw)).expanduser()
            build_trace_cands.append(
                cand.resolve() if cand.is_absolute() else (run_dir / cand).resolve()
            )
        except OSError:
            continue
    build_cov_cands: list[Path] = []
    for raw in build_candidates.get("coverage", []) or []:
        try:
            cand = Path(str(raw)).expanduser()
            build_cov_cands.append(
                cand.resolve() if cand.is_absolute() else (run_dir / cand).resolve()
            )
        except OSError:
            continue
    # The compiled binary may open these paths itself, so their parents are created
    # before the run — as for the configured and rebased paths. They are scan-only
    # fallbacks, though: a `$dumpfile` literal found in a comment or an inactive branch
    # can point at a path the binary never opens, so a creation failure must not block
    # an otherwise valid run.
    if trace_enabled:
        for build_cand in build_trace_cands:
            try:
                build_cand.parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
    if cov_enabled:
        for build_cov in build_cov_cands:
            try:
                build_cov.parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass

    cov_scan_paths: list[Path] = [cov_target, default_cov]
    prev_cov_emitted_p: Path | None = None
    cov_rebased: Path | None = None
    if cov_enabled:
        # A nested --dat-file target (e.g. `reports/coverage.dat`) needs its parent
        # before the simulator writes it; post-run relocation only creates it afterwards.
        cov_target.parent.mkdir(parents=True, exist_ok=True)
        prev_cov_raw = last_sim_state.get("cov_emitted_path")
        if cov_same_build and prev_cov_raw:
            try:
                prev_cov_emitted_p = Path(str(prev_cov_raw)).expanduser().resolve()
            except OSError:
                prev_cov_emitted_p = None
        if prev_cov_emitted_p is not None and cov_same_build:
            # Historical coverage emissions are never purged (a testbench may derive the
            # dataset name from a run counter or runtime input); their rewrites are
            # discovered by the freshness signature. Scanning is read-only until a file
            # proves it was rewritten, so this build's *absolute* emission stays
            # reconcilable after a `--cwd` change — mirroring the trace-side
            # `_previous_dir_scannable` gate.
            if cov_same_cwd or prev_cov_emitted_p.is_absolute():
                if prev_cov_emitted_p not in cov_scan_paths:
                    cov_scan_paths.append(prev_cov_emitted_p)
        # Relative provenance is rebased into the active run directory: the compiled
        # binary writes the same relative path in any --cwd. A rebased path is only
        # *assumed* to be written by this execution, so it is scanned but never purged.
        prev_cov_rel = last_sim_state.get("cov_emitted_rel") if cov_same_build else None
        if prev_cov_rel:
            try:
                # `..` components are preserved; rebasing stays scan-only.
                cov_rebased = (run_dir / str(prev_cov_rel)).resolve()
            except OSError:
                cov_rebased = None
        if cov_rebased is not None:
            cov_rebased.parent.mkdir(parents=True, exist_ok=True)
            if cov_rebased not in cov_scan_paths:
                cov_scan_paths.append(cov_rebased)
        for build_cov in build_cov_cands:
            if build_cov not in cov_scan_paths:
                cov_scan_paths.append(build_cov)

    # Trace artifacts may be emitted below the run directory (e.g. `waves/out.vcd`),
    # so freshness scans cover the run root plus the configured/default target dirs.
    trace_scan_dirs: list[Path] = []
    for cand_dir in (run_dir, trace_target.parent, default_trace.parent):
        if cand_dir not in trace_scan_dirs:
            trace_scan_dirs.append(cand_dir)
    # A trace-config change without a rebuild leaves the compiled $dumpfile path
    # intact; keep its directory in the freshness scans so relocation still works.
    for prev_path in (
        last_sim_state.get("trace_file"),
        last_sim_state.get("trace_emitted_path"),
        last_sim_state.get("trace_emitted_dir"),
    ):
        if not prev_path:
            continue
        try:
            prev_dir = Path(prev_path).expanduser().resolve()
            prev_dir = prev_dir.parent if prev_dir.suffix else prev_dir
        except OSError:
            continue
        if prev_dir not in trace_scan_dirs and _previous_dir_scannable(prev_dir):
            trace_scan_dirs.append(prev_dir)
    if rebased_emitted is not None:
        rebased_dir = rebased_emitted.parent
        if rebased_dir not in trace_scan_dirs:
            trace_scan_dirs.append(rebased_dir)
    for build_cand in build_trace_cands:
        if build_cand.parent not in trace_scan_dirs:
            trace_scan_dirs.append(build_cand.parent)

    # Explicitly known emission paths are freshness-checked regardless of filename
    # extension: configuration accepts any waveform name, so a retarget without a
    # rebuild must still reconcile an already published `waves/trace.dump`. Arbitrary
    # directory discovery keeps the .vcd/.fst suffix filter.
    known_trace_paths: set[Path] = {
        p
        for p in (prev_emitted_p, rebased_emitted, trace_target, default_trace, *build_trace_cands)
        if p is not None
    }

    def _scan_traces() -> dict[Path, tuple[int, ...]]:
        found: dict[Path, tuple[int, ...]] = {}
        for d in trace_scan_dirs:
            if not d.is_dir():
                continue
            try:
                entries = list(d.iterdir())
            except OSError:
                continue
            for f in entries:
                if f.is_symlink() or not f.is_file():
                    # A link is not an artifact this run produced: relocating its target
                    # would move an archived waveform out of its original location and
                    # publish stale data as the current waveform.
                    continue
                try:
                    real = f.resolve()
                except OSError:
                    continue
                if (
                    f.suffix not in (".vcd", ".fst")
                    and f not in known_trace_paths
                    and real not in known_trace_paths
                ):
                    continue
                try:
                    st = f.stat()
                except OSError:
                    continue
                # Aliases (symlinks) to one freshly written waveform must not count as
                # separate outputs, so candidates are keyed by their resolved path.
                found[real] = (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
        # Known paths are stat'ed directly: their directory may be searchable but not
        # listable (mode 0111), so a directory listing cannot establish their baseline
        # and an unchanged earlier artifact would otherwise look freshly written.
        for known in known_trace_paths:
            if known in found:
                continue
            try:
                if known.is_symlink() or not known.is_file():
                    # A candidate recorded from a comment or an inactive branch may name a
                    # directory the executable creates for logs, and a symlink may point at
                    # an archived waveform; only regular files can be trace artifacts.
                    continue
                st = known.stat()
            except OSError:
                continue
            found[known] = (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
        return found

    # Nothing is deleted before the run. The snapshot records what already existed, so
    # only files this run actually wrote (new, or with a changed signature) count as
    # this run's artifacts.
    pre_run_traces: dict[Path, tuple[int, ...]] = _scan_traces() if trace_enabled else {}

    pre_run_cov: dict[Path, tuple[int, ...]] = {}
    if cov_enabled:
        for cov_cand in cov_scan_paths:
            try:
                cov_st = cov_cand.stat()
            except OSError:
                continue
            pre_run_cov[cov_cand] = (
                cov_st.st_mtime_ns,
                cov_st.st_ctime_ns,
                cov_st.st_size,
                cov_st.st_ino,
            )

    def _is_fresh(path: Path, snapshot: dict[Path, tuple[int, ...]]) -> bool:
        """True when this run produced `path`: a new or changed regular file.

        Directories and symlinks are never artifacts of this run: a directory named
        `sim.vcd` would make later queries fail, and a link may point at an archived
        waveform this run never wrote.
        """
        try:
            if path.is_symlink() or not path.is_file():
                return False
            st = path.stat()
        except OSError:
            return False
        cur = (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
        prev = snapshot.get(path)
        return prev is None or cur != prev

    t0 = time.monotonic()
    try:
        proc = _run_capture(cmd, cwd=str(run_dir), timeout=timeout_sec)
    except subprocess.TimeoutExpired as exc:
        elapsed = round(time.monotonic() - t0, 3)
        # Partial artifacts are left on disk (never deleted); they are simply not
        # published, and a later run's freshness check will not mistake them for its own.
        # The output printed before the hang is kept: a timeout is exactly when the log
        # matters most.
        partial = ((exc.stdout or "") + "\n" + (exc.stderr or "")).strip()
        session.snapshot(f"sim_run(timeout={timeout_sec}s)")
        state["last_sim"] = {
            "passed": False,
            "returncode": -1,
            "elapsed_sec": elapsed,
            "failure_count": 1,
            "trace_file": None,
            "coverage_file": None,
            "stdout_lines": partial.splitlines() if partial else [],
            # A timeout must not erase where the compiled $dumpfile writes: the next
            # successful run still has to reconcile a retargeted --file.
            **_preserved_provenance(),
            **_preserved_cov_provenance(),
        }
        message = f"Simulation timed out after {timeout_sec}s: {' '.join(cmd)}"
        if partial:
            message = f"{message}\n{partial}"
        raise RuntimeError(message) from exc
    elapsed = round(time.monotonic() - t0, 3)

    combined_output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    lines = combined_output.splitlines()

    failure_lines: list[dict[str, Any]] = []
    for idx, line in enumerate(lines, start=1):
        if _UVM_SUMMARY_ZERO_RE.match(line) or _UVM_CATCHER_RE.match(line) or _UVM_INFO_RE.match(line):
            continue
        if _SIM_FAIL_RE.search(line):
            tm = _TIME_RE.search(line)
            sim_time = next((g for g in tm.groups() if g is not None), None) if tm else None
            failure_lines.append({
                "line_no": idx,
                "sim_time": int(sim_time) if sim_time else None,
                "text": line.strip(),
            })

    # The compiled coverage output may still use the default name after a
    # `coverage-config --dat-file` retarget; relocate it only when this run proves it
    # wrote the file (purged candidates are absent from the snapshot, unpurged ones
    # must show a changed signature), so a previous run's dataset is never published.
    cov_relocated_from: Path | None = None
    if cov_enabled and not _is_fresh(cov_target, pre_run_cov):
        fresh_cov: list[Path] = []
        for cov_cand in cov_scan_paths:
            if cov_cand == cov_target or not cov_cand.is_file():
                continue
            try:
                cov_post = cov_cand.stat()
            except OSError:
                continue
            cov_sig = (cov_post.st_mtime_ns, cov_post.st_ctime_ns, cov_post.st_size, cov_post.st_ino)
            prev_cov_sig = pre_run_cov.get(cov_cand)
            if prev_cov_sig is None or cov_sig != prev_cov_sig:
                fresh_cov.append(cov_cand)
        if len(fresh_cov) == 1:
            cov_target.parent.mkdir(parents=True, exist_ok=True)
            cov_relocated_from = fresh_cov[0]
            shutil.move(str(fresh_cov[0]), str(cov_target))

    cov_emitted_path: Path | None = None
    cov_emitted_build: str | None = None
    cov_emitted_invocation: str | None = None
    cov_emitted_cwd: str | None = None
    cov_emitted_rel: str | None = None
    if cov_enabled:
        if cov_relocated_from is not None:
            cov_emitted_path = cov_relocated_from
        elif _is_fresh(cov_target, pre_run_cov):
            cov_emitted_path = cov_target
        if cov_emitted_path is not None:
            cov_emitted_build = build_sig
            cov_emitted_invocation = invocation_sig
            cov_emitted_cwd = str(run_dir)
            # Relativity is a property of the compiled output path, not of the current
            # --dat-file setting: a runtime retarget must not erase what this same build
            # already taught us, or a later run in another --cwd cannot rebase it.
            declared_cov = state.get("coverage", {}).get("dat_file", "")
            declared_cov_absolute = False
            if declared_cov:
                try:
                    declared_cov_absolute = Path(str(declared_cov)).expanduser().is_absolute()
                except (OSError, ValueError):
                    declared_cov_absolute = False
            preserved_cov_rel: str | None = None
            preserved_cov_absolute = False
            if cov_same_build:
                prev_cov_rel_learned = last_sim_state.get("cov_emitted_rel")
                prev_cov_path_learned = last_sim_state.get("cov_emitted_path")
                if prev_cov_rel_learned:
                    try:
                        cov_expected = (run_dir / str(prev_cov_rel_learned)).resolve()
                    except OSError:
                        cov_expected = None
                    if cov_expected is not None and cov_emitted_path == cov_expected:
                        preserved_cov_rel = str(prev_cov_rel_learned)
                elif prev_cov_path_learned:
                    try:
                        cov_prev_abs = Path(str(prev_cov_path_learned)).expanduser().resolve()
                    except OSError:
                        cov_prev_abs = None
                    if cov_prev_abs is not None and cov_emitted_path == cov_prev_abs:
                        preserved_cov_absolute = True
            if preserved_cov_rel is not None:
                cov_emitted_rel = preserved_cov_rel
            elif preserved_cov_absolute:
                cov_emitted_rel = None
            elif not declared_cov_absolute:
                try:
                    cov_emitted_rel = os.path.relpath(cov_emitted_path, run_dir)
                except ValueError:
                    cov_emitted_rel = None
        elif cov_same_build:
            # This run produced no dataset: keep what the same compiled binary taught us
            # so a later run can still reconcile its coverage output name.
            prev_cov_path = last_sim_state.get("cov_emitted_path")
            if prev_cov_path:
                cov_emitted_path = Path(prev_cov_path)
                cov_emitted_build = build_sig
                cov_emitted_invocation = last_sim_state.get("cov_emitted_invocation")
                cov_emitted_cwd = last_sim_state.get("cov_emitted_cwd") or str(run_dir)
                cov_emitted_rel = last_sim_state.get("cov_emitted_rel")

    # The testbench's literal $dumpfile may still use a previous name after a
    # trace-config rename; relocate the single freshly emitted trace artifact
    # (new or modified since the pre-run snapshot) to the configured target.
    relocated_from: Path | None = None
    if trace_enabled and not _is_fresh(trace_target, pre_run_traces):
        fresh_traces: list[Path] = []
        for f, sig in _scan_traces().items():
            prev = pre_run_traces.get(f)
            if prev is None or sig != prev:
                fresh_traces.append(f)
        if len(fresh_traces) == 1:
            trace_target.parent.mkdir(parents=True, exist_ok=True)
            relocated_from = fresh_traces[0]
            shutil.move(str(fresh_traces[0]), str(trace_target))

    emitted_path: Path | None = None
    if trace_enabled:
        if relocated_from is not None:
            emitted_path = relocated_from
        elif _is_fresh(trace_target, pre_run_traces):
            emitted_path = trace_target

    # Provenance describes where the *compiled* $dumpfile writes, so it is guarded by
    # build identity (computed before the run): it survives runs that emit nothing (a
    # later run can still reconcile the path) and is dropped after a rebuild.

    # Relativity is taken from the declared trace configuration, never inferred from
    # containment: an absolute $dumpfile that happens to sit inside this run directory
    # is still written to that absolute path in every --cwd.
    declared_trace = state.get("trace", {}).get("file", "")
    declared_absolute = False
    if declared_trace:
        try:
            declared_absolute = Path(str(declared_trace)).expanduser().is_absolute()
        except (OSError, ValueError):
            declared_absolute = False

    emitted_dir: Path | None = None
    emitted_cwd = str(run_dir)
    emitted_build: str | None = None
    emitted_rel: str | None = None
    emitted_invocation: str | None = None
    if emitted_path is not None:
        emitted_dir = emitted_path.parent
        emitted_build = build_sig
        emitted_invocation = invocation_sig
        # Relativity is a property of the compiled $dumpfile path, not of the current
        # --file setting: a runtime retarget must not erase what this same build
        # already taught us, or a later run in another --cwd cannot rebase it.
        preserved_rel: str | None = None
        preserved_absolute = False
        if same_build:
            prev_learned_rel = last_sim_state.get("trace_emitted_rel")
            prev_learned_path = last_sim_state.get("trace_emitted_path")
            if prev_learned_rel:
                try:
                    expected = (run_dir / str(prev_learned_rel)).resolve()
                except OSError:
                    expected = None
                if expected is not None and emitted_path == expected:
                    preserved_rel = str(prev_learned_rel)
            elif prev_learned_path:
                try:
                    prev_abs_p = Path(str(prev_learned_path)).expanduser().resolve()
                except OSError:
                    prev_abs_p = None
                if prev_abs_p is not None and emitted_path == prev_abs_p:
                    preserved_absolute = True
        if preserved_rel is not None:
            emitted_rel = preserved_rel
        elif preserved_absolute:
            emitted_rel = None
        elif not declared_absolute:
            try:
                emitted_rel = os.path.relpath(emitted_path, run_dir)
            except ValueError:
                emitted_rel = None
    elif trace_enabled and same_build:
        # This run produced no waveform: keep the provenance learned from the same
        # compiled binary so a later run can still reconcile its $dumpfile path.
        prev_path = last_sim_state.get("trace_emitted_path")
        prev_dir = last_sim_state.get("trace_emitted_dir")
        prev_cwd = last_sim_state.get("trace_emitted_cwd")
        if prev_path:
            emitted_path = Path(prev_path)
            emitted_dir = Path(prev_dir) if prev_dir else emitted_path.parent
            emitted_cwd = prev_cwd or str(run_dir)
            emitted_build = build_sig
            emitted_rel = last_sim_state.get("trace_emitted_rel")
            emitted_invocation = last_sim_state.get("trace_emitted_invocation")

    fresh_trace = trace_target if (trace_enabled and _is_fresh(trace_target, pre_run_traces)) else None
    fresh_cov = cov_target if (cov_enabled and _is_fresh(cov_target, pre_run_cov)) else None

    passed = proc.returncode == 0 and len(failure_lines) == 0
    result = {
        "passed": passed,
        "returncode": proc.returncode,
        "elapsed_sec": elapsed,
        "failure_count": len(failure_lines),
        "failures": failure_lines,
        "trace_file": str(fresh_trace) if fresh_trace else None,
        "coverage_file": str(fresh_cov) if fresh_cov else None,
        "stdout_lines": lines,
        "command": cmd,
    }
    session.snapshot(f"sim_run(passed={passed})")
    state["last_sim"] = {
        "passed": passed,
        "returncode": proc.returncode,
        "elapsed_sec": elapsed,
        "failure_count": len(failure_lines),
        "trace_file": result["trace_file"],
        "coverage_file": result["coverage_file"],
        "trace_mtime_ns": _artifact_mtime_ns(fresh_trace),
        "coverage_mtime_ns": _artifact_mtime_ns(fresh_cov),
        "trace_signature": _artifact_signature(fresh_trace),
        "coverage_signature": _artifact_signature(fresh_cov),
        # Keep the path/directory the compiled $dumpfile actually writes to, so a
        # later run can still reconcile it after the artifact was relocated.
        "trace_emitted_path": str(emitted_path) if emitted_path is not None else None,
        "trace_emitted_dir": str(emitted_dir) if emitted_dir is not None else None,
        "trace_emitted_cwd": emitted_cwd,
        "trace_emitted_rel": emitted_rel,
        "trace_emitted_build": emitted_build,
        "trace_emitted_invocation": emitted_invocation,
        "cov_emitted_path": str(cov_emitted_path) if cov_emitted_path is not None else None,
        "cov_emitted_cwd": cov_emitted_cwd,
        "cov_emitted_rel": cov_emitted_rel,
        "cov_emitted_build": cov_emitted_build,
        "cov_emitted_invocation": cov_emitted_invocation,
    }
    return result
