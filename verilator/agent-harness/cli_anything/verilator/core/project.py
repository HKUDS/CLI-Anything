"""Project configuration management for cli-anything-verilator."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .session import Session


def _invalidate_build(state: dict[str, Any]) -> None:
    """Mark the recorded build stale after compile inputs change.

    Keeps the artifact record (binary path, mtime) for diagnostics while making
    `sim run` refuse the outdated executable until a rebuild.
    """
    last_build = state.get("last_build")
    if isinstance(last_build, dict):
        last_build["stale"] = True
    else:
        # No active build record (e.g. the first build was undone) — record an
        # explicit marker so run_simulation cannot fall back to an executable
        # left on disk by an earlier build of different compile inputs.
        state["last_build"] = {
            "success": None,
            "stale": True,
            "binary": None,
            "binary_mtime_ns": None,
        }


def invalidate_build(state: dict[str, Any]) -> None:
    """Public alias for compile-input invalidation used by other core modules."""
    _invalidate_build(state)


def create_project(
    session: Session,
    name: str = "soc_tb",
    top_module: str = "top",
    work_dir: str = "obj_dir",
    trace_format: str = "vcd",
    output_path: str | None = None,
) -> dict[str, Any]:
    state = session.new_project(
        name=name,
        top_module=top_module,
        work_dir=work_dir,
        trace_format=trace_format,
    )
    saved_path = None
    if output_path:
        saved_path = session.save_project(output_path)
    return {
        "name": state["name"],
        "top_module": state["top_module"],
        "work_dir": state["work_dir"],
        "trace_format": state["trace"]["format"],
        "path": saved_path,
    }


def add_sources(session: Session, files: list[str]) -> dict[str, Any]:
    state = session.require_open()
    session.snapshot(f"add_sources({len(files)} files)")
    added: list[str] = []
    for f in files:
        norm = str(Path(f).expanduser().resolve())
        if norm not in state["sources"]:
            state["sources"].append(norm)
            added.append(norm)
    if added:
        _invalidate_build(state)
    return {
        "added": added,
        "total_sources": len(state["sources"]),
        "sources": list(state["sources"]),
    }


def remove_source(session: Session, target: str) -> dict[str, Any]:
    state = session.require_open()
    norm = str(Path(target).expanduser().resolve())
    matched = [s for s in state["sources"] if s == norm or s == target or Path(s).name == target]
    if not matched:
        raise ValueError(f"Source file not found in project: {target}")
    session.snapshot(f"remove_source({target})")
    for m in matched:
        state["sources"].remove(m)
    _invalidate_build(state)
    return {
        "removed": matched,
        "total_sources": len(state["sources"]),
        "sources": list(state["sources"]),
    }


def add_include_dirs(session: Session, dirs: list[str]) -> dict[str, Any]:
    state = session.require_open()
    session.snapshot(f"add_include_dirs({len(dirs)} dirs)")
    added: list[str] = []
    for d in dirs:
        norm = str(Path(d).expanduser().resolve())
        if norm not in state["include_dirs"]:
            state["include_dirs"].append(norm)
            added.append(norm)
    if added:
        _invalidate_build(state)
    return {
        "added": added,
        "include_dirs": list(state["include_dirs"]),
    }


def set_define(session: Session, key: str, value: str = "1") -> dict[str, Any]:
    state = session.require_open()
    session.snapshot(f"set_define({key}={value})")
    state["defines"][key] = value
    _invalidate_build(state)
    return {"defines": dict(state["defines"])}


def set_parameter(session: Session, key: str, value: str) -> dict[str, Any]:
    state = session.require_open()
    session.snapshot(f"set_parameter({key}={value})")
    state["parameters"][key] = value
    _invalidate_build(state)
    return {"parameters": dict(state["parameters"])}


def set_top_module(session: Session, top_module: str) -> dict[str, Any]:
    state = session.require_open()
    session.snapshot(f"set_top_module({top_module})")
    old_top = state["top_module"]
    state["top_module"] = top_module
    # -G overrides are scoped to the previous top module; carrying them over would
    # target parameters the new top (e.g. a generated wrapper) does not declare.
    cleared: dict[str, str] = {}
    if top_module != old_top and state.get("parameters"):
        cleared = dict(state["parameters"])
        state["parameters"] = {}
    _invalidate_build(state)
    return {"top_module": state["top_module"], "cleared_parameter_overrides": cleared}


def configure_trace(
    session: Session,
    enabled: bool | None = None,
    fmt: str | None = None,
    trace_file: str | None = None,
    depth: int | None = None,
) -> dict[str, Any]:
    """Update trace settings; omitted arguments keep their current value."""
    state = session.require_open()
    if fmt is not None and fmt not in ("vcd", "fst"):
        raise ValueError(f"Unsupported trace format '{fmt}'. Choose 'vcd' or 'fst'.")
    session.snapshot(f"configure_trace(enabled={enabled}, fmt={fmt})")
    prev = state["trace"]
    prev_fmt = prev.get("format", "vcd")
    new_enabled = prev.get("enabled", True) if enabled is None else enabled
    new_fmt = prev_fmt if fmt is None else fmt
    new_depth = prev.get("depth", 99) if depth is None else depth
    if trace_file is not None:
        new_file = trace_file
    else:
        cur_file = prev.get("file", f"sim.{prev_fmt}")
        # Only follow the format when the filename is still the generated default
        new_file = f"sim.{new_fmt}" if cur_file == f"sim.{prev_fmt}" else cur_file
    # enable/format/depth change the Verilator compile flags; the artifact filename does not
    compile_changed = (
        prev.get("enabled", True) != new_enabled
        or prev_fmt != new_fmt
        or prev.get("depth", 99) != new_depth
    )
    state["trace"]["enabled"] = new_enabled
    state["trace"]["format"] = new_fmt
    state["trace"]["file"] = new_file
    state["trace"]["depth"] = new_depth
    state["gtkw"]["dumpfile"] = state["trace"]["file"]
    if compile_changed:
        _invalidate_build(state)
    return dict(state["trace"])


def configure_coverage(
    session: Session,
    enabled: bool | None = None,
    mode: str | None = None,
    dat_file: str | None = None,
) -> dict[str, Any]:
    """Update coverage settings; omitted arguments keep their current value."""
    state = session.require_open()
    if mode is not None and mode not in ("all", "line", "toggle", "user"):
        raise ValueError(f"Unsupported coverage mode '{mode}'. Choose all, line, toggle, or user.")
    session.snapshot(f"configure_coverage(enabled={enabled}, mode={mode})")
    prev = state["coverage"]
    new_enabled = prev.get("enabled", False) if enabled is None else enabled
    new_mode = prev.get("mode", "all") if mode is None else mode
    new_dat = prev.get("dat_file", "coverage.dat") if dat_file is None else dat_file
    # enable/mode change the Verilator compile flags; the output .dat filename does not
    compile_changed = (
        prev.get("enabled", False) != new_enabled
        or prev.get("mode", "all") != new_mode
    )
    state["coverage"]["enabled"] = new_enabled
    state["coverage"]["mode"] = new_mode
    state["coverage"]["dat_file"] = new_dat
    if compile_changed:
        _invalidate_build(state)
    return dict(state["coverage"])


def generate_filelist(session: Session, output_path: str | None = None) -> dict[str, Any]:
    """Generate a standard EDA .f filelist from the project state."""
    state = session.require_open()
    lines: list[str] = [f"// Generated by cli-anything-verilator for {state['name']}"]
    for inc in state.get("include_dirs", []):
        lines.append(f"+incdir+{inc}")
    for k, v in state.get("defines", {}).items():
        if v is None or v == "":
            lines.append(f"+define+{k}")
        else:
            lines.append(f"+define+{k}={v}")
    for wv in state.get("waivers", []):
        lines.append(wv)
    for src in state.get("sources", []):
        lines.append(src)
    content = "\n".join(lines) + "\n"
    written_path = None
    if output_path:
        p = Path(output_path).expanduser().resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        written_path = str(p)
    return {
        "filelist": content,
        "path": written_path,
        "line_count": len(lines),
    }


def add_waiver_file(session: Session, waiver_path: str) -> dict[str, Any]:
    """Attach a .vlt waiver configuration file to the project."""
    state = session.require_open()
    norm = str(Path(waiver_path).expanduser().resolve())
    session.snapshot(f"add_waiver_file({Path(norm).name})")
    waivers = state.setdefault("waivers", [])
    if norm not in waivers:
        waivers.append(norm)
        # Waivers are verilator command-line inputs: the recorded build no longer matches
        _invalidate_build(state)
    return {
        "added": norm,
        "waivers": list(waivers),
    }


def _config_string(value: str) -> str:
    """Escape a value for a quoted Verilator configuration string."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def append_waiver_rule(
    session: Session,
    waiver_path: str,
    rule: str,
    file_glob: str = "*",
    lines: str | None = None,
    match: str | None = None,
    attach: bool = True,
) -> dict[str, Any]:
    """Append a `lint_off` rule to a .vlt waiver file (creating header if new) and optionally attach it."""
    state = session.require_open()
    p = Path(waiver_path).expanduser().resolve()
    p.parent.mkdir(parents=True, exist_ok=True)

    entry_parts = [f"lint_off -rule {rule.upper()}"]
    if file_glob:
        entry_parts.append(f'-file "{_config_string(file_glob)}"')
    if lines:
        entry_parts.append(f"-lines {lines}")
    if match:
        entry_parts.append(f'-match "{_config_string(match)}"')
    rule_line = " ".join(entry_parts)

    waiver_contents = state.setdefault("_waiver_contents", {})
    if p.is_file():
        existing = p.read_text(encoding="utf-8")
        waiver_contents[str(p)] = existing
        if "`verilator_config" not in existing:
            content = "`verilator_config\n" + existing.rstrip() + "\n" + rule_line + "\n"
        else:
            content = existing.rstrip() + "\n" + rule_line + "\n"
    else:
        waiver_contents[str(p)] = None
        content = f"// Verilator waiver configuration\n`verilator_config\n\n{rule_line}\n"

    session.snapshot(f"append_waiver_rule({rule.upper()})")
    p.write_text(content, encoding="utf-8")
    state.setdefault("_waiver_contents", {})[str(p)] = content

    waivers = state.setdefault("waivers", [])
    if attach and str(p) not in waivers:
        waivers.append(str(p))
    if str(p) in waivers:
        # An attached waiver (new or rewritten) changes the verilator command line
        _invalidate_build(state)

    return {
        "waiver_file": str(p),
        "rule_added": rule_line,
        "attached": str(p) in waivers,
        "waivers": list(waivers),
    }


def get_project_info(session: Session) -> dict[str, Any]:
    state = session.require_open()
    return {
        "name": state["name"],
        "top_module": state["top_module"],
        "work_dir": state["work_dir"],
        "sources": list(state["sources"]),
        "waivers": list(state.get("waivers", [])),
        "include_dirs": list(state["include_dirs"]),
        "defines": dict(state["defines"]),
        "parameters": dict(state["parameters"]),
        "trace": dict(state["trace"]),
        "coverage": dict(state["coverage"]),
        "last_build": state.get("last_build"),
        "last_sim": state.get("last_sim"),
        "project_path": session.project_path,
        "modified": session.modified,
    }
