"""cli-anything-openplc — Agent-native CLI for OpenPLC Editor v4 and Runtime v4.

Commands:
    project create | info | pous | inspect-image
    st      read | write
    ladder  compile-dsl | summarize
    io      validate | sync
    build   compile | upload | simulate | devices | packages
    debug   open | close | list | vars | read | force | unforce | start | stop
    engine  status
    session (interactive REPL)
"""

from __future__ import annotations

import functools
import json
import os
import shlex
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import click

from cli_anything.openplc import __version__
from cli_anything.openplc.core.io_contract import set_device_target, sync_openplc_io_contract, validate_io_contract
from cli_anything.openplc.core.ladder import build_ladder_pou_file, summarize_ladder_pou_file
from cli_anything.openplc.core.project import (
    list_project_pous,
    read_pou_file,
    read_project_summary,
    read_st_pou,
    resolve_pou_path,
    write_pou_file,
    write_st_pou,
)
from cli_anything.openplc.utils.openplc_backend import (
    default_user_data,
    find_openplc_cli,
    is_available,
    resolve_session_socket,
    run_openplc_cli,
    send_debug_request,
)


def _out(ctx: click.Context, data: dict[str, Any]) -> None:
    """Emit JSON or human-readable output based on `--json` flag."""
    if ctx.obj.get("json"):
        click.echo(json.dumps(data, indent=2, ensure_ascii=False))
        return

    if data.get("status") == "error":
        click.secho(f"Error: {data.get('message', 'unknown error')}", fg="red")
        return

    for key, value in data.items():
        if key == "status":
            continue
        if isinstance(value, list):
            click.secho(f"{key} ({len(value)}):", fg="cyan", bold=True)
            for item in value:
                if isinstance(item, dict):
                    parts = [f"{k}={v}" for k, v in item.items()]
                    click.echo(f"  - {', '.join(parts)}")
                else:
                    click.echo(f"  - {item}")
        elif isinstance(value, dict):
            click.secho(f"{key}:", fg="cyan", bold=True)
            for k, v in value.items():
                click.echo(f"  {k}: {v}")
        else:
            click.echo(f"{key}: {value}")


def _handle_error(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        ctx = click.get_current_context()
        try:
            return func(*args, **kwargs)
        except (RuntimeError, ValueError, OSError, json.JSONDecodeError) as exc:
            _out(ctx, {"status": "error", "message": str(exc)})
            if not ctx.obj.get("repl"):
                sys.exit(1)

    return wrapper


def _get_project(ctx: click.Context) -> str:
    return ctx.obj.get("project") or os.getcwd()


def _load_json_arg(file_path: str | None, raw_json: str | None, label: str) -> Any:
    if bool(file_path) == bool(raw_json):
        raise ValueError(f"Provide exactly one of --file or --spec for {label}.")
    if file_path:
        return json.loads(Path(file_path).read_text(encoding="utf-8"))
    assert raw_json is not None
    return json.loads(raw_json)


@click.group(invoke_without_command=True)
@click.option("--json", "use_json", is_flag=True, help="Output structured JSON for agent consumption.")
@click.option("--project", "-p", "project", default=None, help="Path to OpenPLC project directory.")
@click.option("--user-data", default=None, help="Override OpenPLC Editor user-data directory.")
@click.pass_context
def cli(ctx: click.Context, use_json: bool, project: str | None, user_data: str | None) -> None:
    """cli-anything-openplc — Agent-native CLI for OpenPLC Editor v4 & Runtime v4."""
    ctx.ensure_object(dict)
    ctx.obj["json"] = use_json
    ctx.obj["project"] = os.path.abspath(project) if project else None
    ctx.obj["user_data"] = user_data
    ctx.obj["repl"] = ctx.obj.get("repl", False)
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


# ── Project ────────────────────────────────────────────────────────────


@cli.group()
def project() -> None:
    """Manage OpenPLC Editor v4 projects and inspect I/O image."""


@project.command("create")
@click.argument("name", required=False, default=None)
@click.option("--path", "dest_path", default=None, help="Parent directory where `<name>/` will be created.")
@click.option("--type", "project_type", default="plc-project", type=click.Choice(["plc-project", "plc-library"]))
@click.option("--language", default="ld", type=click.Choice(["st", "il", "ld", "sfc", "fbd"]), help="Initial POU language.")
@click.option("--time", "interval", default="T#20ms", help="Cyclic task interval.")
@click.option("--from-json", "from_json", default=None, help="Create project from JSON fixture file.")
@click.option("--force", is_flag=True, help="Overwrite existing directory.")
@click.pass_context
@_handle_error
def project_create(
    ctx: click.Context,
    name: str | None,
    dest_path: str | None,
    project_type: str,
    language: str,
    interval: str,
    from_json: str | None,
    force: bool,
) -> None:
    """Create a new OpenPLC v4 project or library via `openplc-cli create`."""
    if from_json:
        args = ["create", "--from-json", os.path.abspath(from_json)]
    else:
        if not name or not dest_path:
            raise ValueError("Provide <name> and --path <parent_dir>, or pass --from-json <file>.")
        args = [
            "create",
            name,
            "--path",
            os.path.abspath(dest_path),
            "--type",
            project_type,
            "--language",
            language,
            "--time",
            interval,
        ]
    if force:
        args.append("--force")
    res = run_openplc_cli(args, user_data=ctx.obj.get("user_data"))
    _out(ctx, {"status": "ok", **res})


@project.command("info")
@click.pass_context
@_handle_error
def project_info(ctx: click.Context) -> None:
    """Read project.json, tasks, globals, servers, and POUs."""
    _out(ctx, read_project_summary(_get_project(ctx)))


@project.command("pous")
@click.pass_context
@_handle_error
def project_pous(ctx: click.Context) -> None:
    """List all POUs in the project."""
    pous = list_project_pous(_get_project(ctx))
    _out(ctx, {"status": "ok", "pous": pous})


@project.command("inspect-image")
@click.option("--target", default="OpenPLC Runtime v4", help="Target board name.")
@click.option("--verbose", is_flag=True, help="Include detailed producer diagnostics.")
@click.pass_context
@_handle_error
def project_inspect_image(ctx: click.Context, target: str, verbose: bool) -> None:
    """Inspect I/O image sizes and located variables without building."""
    args = ["inspect", "image", _get_project(ctx), "--target", target]
    if verbose:
        args.append("--verbose")
    res = run_openplc_cli(args, user_data=ctx.obj.get("user_data"))
    _out(ctx, {"status": "ok", **res})


@project.command("set-target")
@click.option("--board", required=True, help='Target board name (e.g. "OpenPLC Runtime v4", "ESP32").')
@click.option("--port", "serial_port", default=None, help="Serial communication port (e.g. /dev/ttyUSB0, COM3).")
@click.option("--runtime-ip", default=None, help="Runtime IP address for network targets.")
@click.pass_context
@_handle_error
def project_set_target(ctx: click.Context, board: str, serial_port: str | None, runtime_ip: str | None) -> None:
    """Configure target board, serial port, or Runtime IP in `devices/configuration.json`."""
    res = set_device_target(_get_project(ctx), board=board, serial_port=serial_port, runtime_ip=runtime_ip)
    _out(ctx, res)


@cli.group()
def pou() -> None:
    """Read and write POUs across all OpenPLC v4 languages."""


@pou.command("read")
@click.argument("name")
@click.option("--kind", default="program", type=click.Choice(["program", "function", "function-block"]))
@click.option("--language", default="st", type=click.Choice(["st", "il", "ld", "fbd", "sfc", "py", "cpp"]))
@click.pass_context
@_handle_error
def pou_read(ctx: click.Context, name: str, kind: str, language: str) -> None:
    """Read any POU file by language."""
    content = read_pou_file(_get_project(ctx), kind, name, language)
    _out(ctx, {"status": "ok", "kind": kind, "name": name, "language": language, "content": content})


@pou.command("write")
@click.argument("name")
@click.option("--kind", default="program", type=click.Choice(["program", "function", "function-block"]))
@click.option("--language", default="st", type=click.Choice(["st", "il", "ld", "fbd", "sfc", "py", "cpp"]))
@click.option("--file", "source_file", default=None, help="Path to source file.")
@click.option("--code", default=None, help="Inline POU source code.")
@click.option("--validate", is_flag=True, help="Run `openplc-cli compile` after writing.")
@click.option("--target", default="OpenPLC Runtime v4", help="Compile target for --validate.")
@click.pass_context
@_handle_error
def pou_write(
    ctx: click.Context,
    name: str,
    kind: str,
    language: str,
    source_file: str | None,
    code: str | None,
    validate: bool,
    target: str,
) -> None:
    """Write any POU file and optionally compile-validate it."""
    if bool(source_file) == bool(code):
        raise ValueError("Provide exactly one of --file or --code.")
    content = Path(source_file).read_text(encoding="utf-8") if source_file else str(code)
    proj = _get_project(ctx)
    out_path = write_pou_file(proj, kind, name, content, language)
    result: dict[str, Any] = {"status": "ok", "language": language, "path": str(out_path)}
    if validate:
        result["compile"] = run_openplc_cli(
            ["compile", proj, "--target", target],
            timeout=180,
            user_data=ctx.obj.get("user_data"),
        )
    _out(ctx, result)


# ── Structured Text ────────────────────────────────────────────────────


@cli.group()
def st() -> None:
    """Read and write Structured Text (.st) POUs."""


@st.command("read")
@click.argument("name")
@click.option("--kind", default="program", type=click.Choice(["program", "function", "function-block"]))
@click.pass_context
@_handle_error
def st_read(ctx: click.Context, name: str, kind: str) -> None:
    """Read a Structured Text POU."""
    proj = _get_project(ctx)
    content = read_st_pou(proj, kind, name)
    _out(ctx, {"status": "ok", "kind": kind, "name": name, "content": content})


@st.command("write")
@click.argument("name")
@click.option("--kind", default="program", type=click.Choice(["program", "function", "function-block"]))
@click.option("--file", "source_file", default=None, help="Path to .st source file.")
@click.option("--code", default=None, help="Inline Structured Text code.")
@click.option("--validate", is_flag=True, help="Run `openplc-cli compile` after writing.")
@click.option("--target", default="OpenPLC Runtime v4", help="Compile target for --validate.")
@click.pass_context
@_handle_error
def st_write(
    ctx: click.Context,
    name: str,
    kind: str,
    source_file: str | None,
    code: str | None,
    validate: bool,
    target: str,
) -> None:
    """Write a Structured Text POU and optionally compile-validate it."""
    if bool(source_file) == bool(code):
        raise ValueError("Provide exactly one of --file or --code.")
    content = Path(source_file).read_text(encoding="utf-8") if source_file else str(code)
    proj = _get_project(ctx)
    out_path = write_st_pou(proj, kind, name, content)
    result: dict[str, Any] = {"status": "ok", "path": str(out_path)}
    if validate:
        result["compile"] = run_openplc_cli(
            ["compile", proj, "--target", target],
            timeout=180,
            user_data=ctx.obj.get("user_data"),
        )
    _out(ctx, result)


# ── Ladder DSL ─────────────────────────────────────────────────────────


@cli.group()
def ladder() -> None:
    """Compile declarative Ladder DSL specs to .ld and summarize rungs."""


@ladder.command("compile-dsl")
@click.option("--file", "spec_file", default=None, help="JSON file containing Ladder POU spec.")
@click.option("--spec", "spec_json", default=None, help="Inline JSON string for Ladder POU spec.")
@click.option("--validate", is_flag=True, help="Run `openplc-cli compile` after generating .ld.")
@click.option("--target", default="OpenPLC Runtime v4", help="Compile target for --validate.")
@click.pass_context
@_handle_error
def ladder_compile_dsl(
    ctx: click.Context,
    spec_file: str | None,
    spec_json: str | None,
    validate: bool,
    target: str,
) -> None:
    """Compile declarative Ladder DSL into an OpenPLC Editor v4 `.ld` file."""
    spec = _load_json_arg(spec_file, spec_json, "ladder spec")
    proj = _get_project(ctx)
    kind = spec.get("kind", "program")
    name = spec["name"]
    ld_content = build_ladder_pou_file(spec)
    out_path = resolve_pou_path(proj, kind, name, "ld")
    out_path.write_text(ld_content, encoding="utf-8")
    summary = summarize_ladder_pou_file(ld_content)
    payload: dict[str, Any] = {"status": "ok", "path": str(out_path), "summary": summary}
    if validate:
        payload["compile"] = run_openplc_cli(
            ["compile", proj, "--target", target],
            timeout=180,
            user_data=ctx.obj.get("user_data"),
        )
    _out(ctx, payload)


@ladder.command("summarize")
@click.argument("name")
@click.option("--kind", default="program", type=click.Choice(["program", "function", "function-block"]))
@click.pass_context
@_handle_error
def ladder_summarize(ctx: click.Context, name: str, kind: str) -> None:
    """Summarize contacts, blocks, and coils in an existing `.ld` POU."""
    path = resolve_pou_path(_get_project(ctx), kind, name, "ld")
    if not path.is_file():
        raise RuntimeError(f"Ladder POU not found: {path}")
    _out(ctx, summarize_ladder_pou_file(path.read_text(encoding="utf-8")))


# ── I/O Contract ───────────────────────────────────────────────────────


@cli.group()
def io() -> None:
    """Validate and sync Runtime v4 Modbus TCP (%QX/%QW) I/O contracts."""


@io.command("validate")
@click.option("--file", "entries_file", default=None, help="JSON array of I/O mapping entries.")
@click.option("--spec", "entries_json", default=None, help="Inline JSON array of I/O mapping entries.")
@click.option("--allow-unbacked-inputs", is_flag=True, help="Allow %IX/%IW addresses.")
@click.pass_context
@_handle_error
def io_validate(
    ctx: click.Context,
    entries_file: str | None,
    entries_json: str | None,
    allow_unbacked_inputs: bool,
) -> None:
    """Validate I/O mappings without modifying project files."""
    entries = _load_json_arg(entries_file, entries_json, "I/O entries")
    mapped = validate_io_contract(entries, allow_unbacked_inputs=allow_unbacked_inputs)
    _out(ctx, {"status": "ok", "count": len(mapped), "mappings": mapped})


@io.command("sync")
@click.option("--file", "entries_file", default=None, help="JSON array of I/O mapping entries.")
@click.option("--spec", "entries_json", default=None, help="Inline JSON array of I/O mapping entries.")
@click.option("--mode", default="modbus", type=click.Choice(["modbus", "hardware"]), help="modbus (Runtime v4) or hardware (ESP32/Arduino physical GPIO).")
@click.option("--board", default="OpenPLC Runtime v4", help="Target board name in devices/configuration.json.")
@click.option("--port", "serial_port", default=None, help="Serial communication port for hardware targets.")
@click.option("--runtime-ip", default="127.0.0.1", help="Runtime IP address in devices/configuration.json.")
@click.option("--enable-modbus/--disable-modbus", default=None, help="Override whether devices/servers/modbus_tcp.json is written.")
@click.option("--allow-unbacked-inputs", is_flag=True, help="Allow %IX/%IW addresses.")
@click.option("--modbus-host", default="0.0.0.0", help="Modbus TCP bind interface.")
@click.option("--modbus-port", default=502, type=int, help="Modbus TCP port.")
@click.option("--slave-id", default=1, type=int, help="Modbus TCP slave ID.")
@click.option("--qx-bits", default=64, type=int, help="Modbus coil buffer size in bits.")
@click.option("--qw-count", default=32, type=int, help="Modbus holding register count.")
@click.pass_context
@_handle_error
def io_sync(
    ctx: click.Context,
    entries_file: str | None,
    entries_json: str | None,
    mode: str,
    board: str,
    serial_port: str | None,
    runtime_ip: str,
    enable_modbus: bool | None,
    allow_unbacked_inputs: bool,
    modbus_host: str,
    modbus_port: int,
    slave_id: int,
    qx_bits: int,
    qw_count: int,
) -> None:
    """Validate and write `project.json` globals and target device / Modbus TCP config."""
    entries = _load_json_arg(entries_file, entries_json, "I/O entries")
    res = sync_openplc_io_contract(
        _get_project(ctx),
        entries,
        mode=mode,
        board=board,
        serial_port=serial_port,
        runtime_ip=runtime_ip,
        allow_unbacked_inputs=allow_unbacked_inputs,
        enable_modbus=enable_modbus,
        modbus_host=modbus_host,
        modbus_port=modbus_port,
        slave_id=slave_id,
        qx_bits=qx_bits,
        qw_count=qw_count,
    )
    _out(ctx, res)


# ── Build, Upload, Simulate ────────────────────────────────────────────


@cli.group()
def build() -> None:
    """Compile, upload to Runtime v4, run simulator, and discover targets."""


@build.command("compile")
@click.option("--target", default="OpenPLC Runtime v4", help="Target board name.")
@click.option("--port", default=None, help="Serial port if compiling for serial target.")
@click.option("--clean", is_flag=True, help="Clean build artifacts first.")
@click.option("--hmi-test-readout", is_flag=True, help="Enable HMI test readout firmware flag.")
@click.pass_context
@_handle_error
def build_compile(ctx: click.Context, target: str, port: str | None, clean: bool, hmi_test_readout: bool) -> None:
    """Compile the OpenPLC project."""
    args = ["compile", _get_project(ctx), "--target", target]
    if port:
        args.extend(["--port", port])
    if clean:
        args.append("--clean")
    if hmi_test_readout:
        args.append("--hmi-test-readout")
    res = run_openplc_cli(args, timeout=180, user_data=ctx.obj.get("user_data"))
    _out(ctx, {"status": "ok", **res})


@build.command("upload")
@click.option("--host", default=None, help="Runtime v4 host (e.g. 127.0.0.1).")
@click.option("--port", default=None, help="Serial port for microcontroller targets.")
@click.option("--target", default="OpenPLC Runtime v4", help="Target board name.")
@click.option("--yes", "-y", is_flag=True, help="Approve stopping a RUNNING PLC before upload.")
@click.option("--clean", is_flag=True, help="Clean build before upload.")
@click.pass_context
@_handle_error
def build_upload(
    ctx: click.Context,
    host: str | None,
    port: str | None,
    target: str,
    yes: bool,
    clean: bool,
) -> None:
    """Compile and upload project to OpenPLC Runtime v4 or serial device."""
    if not host and not port:
        host = os.environ.get("OPENPLC_RUNTIME_HOST", "127.0.0.1")
    args = ["upload", _get_project(ctx), "--target", target]
    if host:
        args.extend(["--host", host])
    if port:
        args.extend(["--port", port])
    if yes:
        args.append("--yes")
    if clean:
        args.append("--clean")
    res = run_openplc_cli(args, timeout=180, user_data=ctx.obj.get("user_data"))
    _out(ctx, {"status": "ok", **res})


@build.command("simulate")
@click.option("--duration-ms", default=3000, type=int, help="Bounded simulation duration in milliseconds.")
@click.option("--clean", is_flag=True, help="Clean build before simulation.")
@click.pass_context
@_handle_error
def build_simulate(ctx: click.Context, duration_ms: int, clean: bool) -> None:
    """Run headless `openplc-cli simulate` for a bounded duration."""
    executable, prefix = find_openplc_cli()
    ud = ctx.obj.get("user_data") or default_user_data()
    cmd = [executable, *prefix, "simulate", _get_project(ctx), "--json", "--user-data", ud]
    if clean:
        cmd.append("--clean")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    timed_out = False
    try:
        stdout, stderr = proc.communicate(timeout=max(0.5, duration_ms / 1000.0))
    except subprocess.TimeoutExpired:
        timed_out = True
        proc.terminate()
        stdout, stderr = proc.communicate(timeout=5)
    _out(
        ctx,
        {
            "status": "ok",
            "timedOutBounded": timed_out,
            "exitCode": proc.returncode,
            "stdout": stdout.strip(),
            "stderr": stderr.strip(),
        },
    )


@build.command("devices")
@click.option("--timeout", default=None, type=int, help="Discovery timeout in milliseconds.")
@click.pass_context
@_handle_error
def build_devices(ctx: click.Context, timeout: int | None) -> None:
    """Discover connected USB/serial devices."""
    args = ["devices"]
    if timeout is not None:
        args.extend(["--timeout", str(timeout)])
    res = run_openplc_cli(args, user_data=ctx.obj.get("user_data"))
    _out(ctx, {"status": "ok", **res})


@build.command("packages")
@click.pass_context
@_handle_error
def build_packages(ctx: click.Context) -> None:
    """List supported board targets and installed VPP packages."""
    res = run_openplc_cli(["packages", "list"], user_data=ctx.obj.get("user_data"))
    _out(ctx, {"status": "ok", **res})


@build.command("packages-install")
@click.argument("paths", nargs=-1, required=True)
@click.pass_context
@_handle_error
def build_packages_install(ctx: click.Context, paths: tuple[str, ...]) -> None:
    """Install one or more `.vpp` board packages or directories."""
    resolved = [os.path.abspath(p) for p in paths]
    res = run_openplc_cli(["packages", "install", *resolved], user_data=ctx.obj.get("user_data"))
    _out(ctx, {"status": "ok", **res})


# ── Live Debug (NDJSON Unix Socket) ────────────────────────────────────


@cli.group()
def debug() -> None:
    """Open and control live OpenPLC debug sessions over NDJSON Unix sockets."""


@debug.command("open")
@click.option("--host", default=None, help="Runtime v4 host.")
@click.option("--port", default=None, help="Serial port for microcontroller targets.")
@click.option("--target", default="OpenPLC Runtime v4", help="Target board name.")
@click.option("--upload-if-needed", is_flag=True, help="Upload project if runtime program differs.")
@click.pass_context
@_handle_error
def debug_open(ctx: click.Context, host: str | None, port: str | None, target: str, upload_if_needed: bool) -> None:
    """Open a persistent debug session."""
    args = ["debug", "open", _get_project(ctx), "--target", target]
    if port:
        args.extend(["--port", port])
    else:
        runtime_host = host or os.environ.get("OPENPLC_RUNTIME_HOST", "127.0.0.1")
        args.extend(["--host", runtime_host])
    if upload_if_needed:
        args.append("--upload-if-needed")
    res = run_openplc_cli(args, user_data=ctx.obj.get("user_data"))
    _out(ctx, {"status": "ok", **res})


@debug.command("list")
@click.pass_context
@_handle_error
def debug_list(ctx: click.Context) -> None:
    """List active debug sessions."""
    res = run_openplc_cli(["debug", "list"], user_data=ctx.obj.get("user_data"))
    _out(ctx, {"status": "ok", **res})


@debug.command("close")
@click.option("--session", "session_id", default=None, help="Session ID to close.")
@click.option("--all", "close_all", is_flag=True, help="Close all active sessions.")
@click.option("--keep-forces", is_flag=True, help="Keep forced values on close.")
@click.pass_context
@_handle_error
def debug_close(ctx: click.Context, session_id: str | None, close_all: bool, keep_forces: bool) -> None:
    """Close one or all active debug sessions."""
    args = ["debug", "close"]
    if close_all:
        args.append("--all")
    elif session_id:
        args.extend(["--session", session_id])
    else:
        raise ValueError("Provide --session <id> or --all.")
    if keep_forces:
        args.append("--keep-forces")
    res = run_openplc_cli(args, user_data=ctx.obj.get("user_data"))
    _out(ctx, {"status": "ok", **res})


def _sock_call(ctx: click.Context, session_id: str, kind: str, params: dict[str, Any] | None = None) -> None:
    sock_path = resolve_session_socket(session_id, user_data=ctx.obj.get("user_data"))
    result = send_debug_request(sock_path, kind, params)
    _out(ctx, {"status": "ok", "session": session_id, "kind": kind, "result": result})


@debug.command("status")
@click.option("--session", "session_id", required=True, help="Debug session ID.")
@click.pass_context
@_handle_error
def debug_status(ctx: click.Context, session_id: str) -> None:
    """Query live PLC debug session status."""
    _sock_call(ctx, session_id, "status")


@debug.command("vars")
@click.option("--session", "session_id", required=True, help="Debug session ID.")
@click.pass_context
@_handle_error
def debug_vars(ctx: click.Context, session_id: str) -> None:
    """List debug variables from an active session."""
    _sock_call(ctx, session_id, "list-vars")


@debug.command("read")
@click.option("--session", "session_id", required=True, help="Debug session ID.")
@click.argument("variables", nargs=-1, required=True)
@click.pass_context
@_handle_error
def debug_read(ctx: click.Context, session_id: str, variables: tuple[str, ...]) -> None:
    """Read live variable values (`Config0:<Var>` or `<pou>:<Var>`)."""
    _sock_call(ctx, session_id, "read", {"names": list(variables)})


@debug.command("force")
@click.option("--session", "session_id", required=True, help="Debug session ID.")
@click.argument("variable")
@click.argument("value")
@click.pass_context
@_handle_error
def debug_force(ctx: click.Context, session_id: str, variable: str, value: str) -> None:
    """Force a PLC variable to a value (e.g. true, false, 42)."""
    _sock_call(ctx, session_id, "force", {"name": variable, "value": str(value)})


@debug.command("unforce")
@click.option("--session", "session_id", required=True, help="Debug session ID.")
@click.argument("variable")
@click.pass_context
@_handle_error
def debug_unforce(ctx: click.Context, session_id: str, variable: str) -> None:
    """Release a forced PLC variable."""
    _sock_call(ctx, session_id, "unforce", {"name": variable})


@debug.command("watch")
@click.option("--session", "session_id", required=True, help="Debug session ID.")
@click.argument("variables", nargs=-1, required=True)
@click.pass_context
@_handle_error
def debug_watch(ctx: click.Context, session_id: str, variables: tuple[str, ...]) -> None:
    """Subscribe variables to a watch list."""
    _sock_call(ctx, session_id, "watch", {"names": list(variables)})


@debug.command("poll")
@click.option("--session", "session_id", required=True, help="Debug session ID.")
@click.pass_context
@_handle_error
def debug_poll(ctx: click.Context, session_id: str) -> None:
    """Poll latest values for watched variables."""
    _sock_call(ctx, session_id, "poll")


@debug.command("unwatch")
@click.option("--session", "session_id", required=True, help="Debug session ID.")
@click.argument("variables", nargs=-1, required=True)
@click.pass_context
@_handle_error
def debug_unwatch(ctx: click.Context, session_id: str, variables: tuple[str, ...]) -> None:
    """Remove variables from the watch list."""
    _sock_call(ctx, session_id, "unwatch", {"names": list(variables)})


@debug.command("start")
@click.option("--session", "session_id", required=True, help="Debug session ID.")
@click.pass_context
@_handle_error
def debug_start(ctx: click.Context, session_id: str) -> None:
    """Start PLC execution."""
    _sock_call(ctx, session_id, "start")


@debug.command("stop")
@click.option("--session", "session_id", required=True, help="Debug session ID.")
@click.pass_context
@_handle_error
def debug_stop(ctx: click.Context, session_id: str) -> None:
    """Stop PLC execution."""
    _sock_call(ctx, session_id, "stop")


# ── Engine ─────────────────────────────────────────────────────────────


@cli.group()
def engine() -> None:
    """Inspect OpenPLC CLI availability and runtime environment."""


@engine.command("status")
@click.pass_context
def engine_status(ctx: click.Context) -> None:
    """Check whether `openplc-cli` or AppImage is available."""
    available = is_available()
    exe, prefix = find_openplc_cli() if available else (None, [])
    _out(
        ctx,
        {
            "status": "ok",
            "available": available,
            "executable": exe,
            "prefixArgs": prefix,
            "userData": ctx.obj.get("user_data") or default_user_data(),
            "runtimeHost": os.environ.get("OPENPLC_RUNTIME_HOST", "127.0.0.1"),
        },
    )


def _tcp_probe(host: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


@engine.command("runtime-check")
@click.option("--host", default=None, help="Runtime v4 host (default OPENPLC_RUNTIME_HOST or 127.0.0.1).")
@click.option("--port", default=8443, type=int, help="Runtime v4 HTTPS API port.")
@click.option("--modbus-port", default=502, type=int, help="Modbus TCP server port.")
@click.option("--timeout", default=2.0, type=float, help="Socket probe timeout in seconds.")
@click.pass_context
def engine_runtime_check(ctx: click.Context, host: str | None, port: int, modbus_port: int, timeout: float) -> None:
    """Probe whether OpenPLC Runtime v4 API and Modbus TCP ports are reachable."""
    target_host = host or os.environ.get("OPENPLC_RUNTIME_HOST", "127.0.0.1")
    api_up = _tcp_probe(target_host, port, timeout)
    modbus_up = _tcp_probe(target_host, modbus_port, timeout)
    _out(
        ctx,
        {
            "status": "ok",
            "host": target_host,
            "apiPort": port,
            "apiReachable": api_up,
            "modbusPort": modbus_port,
            "modbusReachable": modbus_up,
        },
    )


# ── Interactive REPL ───────────────────────────────────────────────────


@cli.command()
@click.pass_context
def session(ctx: click.Context) -> None:
    """Start an interactive REPL session."""
    ctx.obj["repl"] = True

    try:
        from cli_anything.openplc.utils.repl_skin import ReplSkin

        skin = ReplSkin("openplc", version=__version__)
        skin.print_banner()
    except ImportError:
        skin = None
        click.secho("cli-anything-openplc REPL", fg="green", bold=True)
        click.echo("Type 'help' for commands, 'exit' to quit.\n")

    from prompt_toolkit import PromptSession
    from prompt_toolkit.history import InMemoryHistory

    prompt_session = PromptSession(history=InMemoryHistory())
    project_path = ctx.obj.get("project")
    project_name = os.path.basename(project_path) if project_path else "no-project"

    while True:
        try:
            prompt_text = skin.prompt(project_name=project_name, modified=False) if skin else f"openplc ({project_name})> "
            line = prompt_session.prompt(prompt_text).strip()
            if not line:
                continue
            if line in ("exit", "quit", "q"):
                break
            if line == "help":
                click.echo(cli.get_help(click.Context(cli)))
                continue

            try:
                args = shlex.split(line)
            except ValueError as exc:
                click.secho(f"Parse error: {exc}", fg="red")
                continue

            try:
                cli.main(args=args, standalone_mode=False, obj=ctx.obj)
            except SystemExit:
                pass
            except click.exceptions.UsageError as exc:
                click.secho(str(exc), fg="red")
        except KeyboardInterrupt:
            continue
        except EOFError:
            break

    if skin:
        skin.print_goodbye()
    else:
        click.echo("Goodbye.")


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
