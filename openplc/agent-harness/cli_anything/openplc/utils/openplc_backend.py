"""Backend process & debug-socket helpers for OpenPLC Editor v4 CLI (`openplc-cli`)."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import uuid
from pathlib import Path
from typing import Any


def find_openplc_cli() -> tuple[str, list[str]]:
    """Locate `openplc-cli` binary or OpenPLC Editor AppImage (`--cli`).

    Returns:
        Tuple of `(executable_path, prefix_args)`.
    """
    env_cli = os.environ.get("OPENPLC_CLI_BIN")
    if env_cli and Path(env_cli).is_file():
        return env_cli, []

    which_cli = shutil.which("openplc-cli")
    if which_cli:
        return which_cli, []

    local_cli = Path.home() / ".local" / "bin" / "openplc-cli"
    if local_cli.is_file():
        return str(local_cli), []

    env_appimage = os.environ.get("OPENPLC_APPIMAGE_PATH")
    if env_appimage and Path(env_appimage).is_file():
        return env_appimage, ["--cli"]

    for candidate in sorted(Path.home().glob("OpenPLC.Editor-*.AppImage"), reverse=True):
        if candidate.is_file():
            return str(candidate), ["--cli"]

    raise RuntimeError(
        "OpenPLC CLI not found. Install OpenPLC Editor v4 and run `openplc-cli install-cli`, "
        "or set OPENPLC_CLI_BIN / OPENPLC_APPIMAGE_PATH."
    )


def default_user_data() -> str:
    """Return OpenPLC Editor user-data directory."""
    return os.environ.get("OPENPLC_USER_DATA") or str(Path.home() / ".config" / "open-plc-editor")


def is_available() -> bool:
    """Return True when `openplc-cli` or AppImage can be resolved."""
    try:
        find_openplc_cli()
        return True
    except RuntimeError:
        return False


def _summarize_stderr(stderr: str) -> str | None:
    lines = [
        line.strip()
        for line in stderr.splitlines()
        if line.strip()
        and not line.startswith("Fontconfig warning:")
        and not line.startswith("Skipping creation.")
        and not line.startswith("File already exists")
    ]
    if not lines:
        return None
    return "\n".join(lines[-20:])


def run_openplc_cli(
    args: list[str],
    *,
    timeout: int = 120,
    user_data: str | None = None,
    extra_env: dict[str, str] | None = None,
    use_user_data: bool = True,
) -> dict[str, Any]:
    """Execute `openplc-cli ... --json` safely without shell interpolation."""
    executable, prefix = find_openplc_cli()
    cmd = [executable, *prefix, *args]
    if "--json" not in cmd:
        cmd.append("--json")
    ud = user_data or default_user_data()
    if use_user_data and ud and "--user-data" not in cmd:
        cmd.extend(["--user-data", ud])

    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"openplc-cli timed out after {timeout}s: {' '.join(args)}") from exc

    stdout = proc.stdout.strip()
    stderr_summary = _summarize_stderr(proc.stderr or "")
    parsed: dict[str, Any] | None = None
    if stdout:
        try:
            parsed = json.loads(stdout)
        except json.JSONDecodeError:
            parsed = None

    if proc.returncode != 0:
        if parsed and isinstance(parsed, dict):
            err = parsed.get("error") or {}
            code = err.get("code", f"exit_{proc.returncode}")
            msg = err.get("message") or stdout
            if stderr_summary:
                msg = f"{msg}\n{stderr_summary}"
            raise RuntimeError(f"openplc-cli failed ({code}, exit {proc.returncode}): {msg}")
        detail = stderr_summary or stdout or f"exit code {proc.returncode}"
        raise RuntimeError(f"openplc-cli failed (exit {proc.returncode}): {detail}")

    if parsed is not None:
        if stderr_summary:
            parsed.setdefault("stderrSummary", stderr_summary)
        return parsed

    return {"ok": True, "raw": stdout, **({"stderrSummary": stderr_summary} if stderr_summary else {})}


def resolve_session_socket(session_id: str, user_data: str | None = None) -> Path:
    """Resolve `<user-data>/User/cli-sessions/<session_id>.sock` path."""
    ud = Path(user_data or default_user_data())
    sock_path = ud / "User" / "cli-sessions" / f"{session_id}.sock"
    if not sock_path.exists():
        raise RuntimeError(f"Debug session socket not found: {sock_path}")
    return sock_path


_REQ_COUNTER = 0


def send_debug_request(
    sock_path: Path | str,
    kind: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: float = 10.0,
) -> Any:
    """Send a single NDJSON request (`{id, kind, ...}`) to an OpenPLC debug session socket."""
    global _REQ_COUNTER
    _REQ_COUNTER += 1
    payload: dict[str, Any] = {"id": _REQ_COUNTER, "kind": kind}
    if params:
        payload.update(params)

    encoded = (json.dumps(payload) + "\n").encode("utf-8")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(sock_path))
        sock.sendall(encoded)

        buf = b""
        while b"\n" not in buf:
            chunk = sock.recv(65536)
            if not chunk:
                break
            buf += chunk

    if not buf.strip():
        raise RuntimeError("Debug socket closed without returning a response.")

    line = buf.split(b"\n", 1)[0].decode("utf-8")
    resp = json.loads(line)
    if resp.get("error"):
        err = resp["error"]
        raise RuntimeError(f"Debug error ({err.get('code', 'unknown')}): {err.get('message', err)}")
    if resp.get("ok") is False:
        raise RuntimeError(f"Debug request failed: {resp}")
    return resp.get("data") if "data" in resp else resp.get("result")
