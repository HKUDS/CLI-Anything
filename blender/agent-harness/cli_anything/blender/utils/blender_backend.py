"""Blender backend — invoke Blender headless for rendering.

Requires: blender (system package)
    apt install blender
"""

import glob
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from importlib import resources
from pathlib import Path
from typing import Optional

_BAT_SET_RE = re.compile(
    r'^\s*(?:if\s+not\s+defined\s+\w+\s+)?set\s+"?(?P<key>ZLUDA_EXE|BLENDER_EXE)=(?P<val>[^"\r\n]+)"?',
    re.IGNORECASE,
)


def _parse_wrapper_executables(wrapper_path: Path) -> tuple[Optional[str], Optional[str]]:
    """Extract ZLUDA_EXE and BLENDER_EXE configured in a wrapper batch file."""
    try:
        content = wrapper_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, None

    configured: dict[str, str] = {}
    for line in content.splitlines():
        match = _BAT_SET_RE.match(line)
        if match:
            key = match.group("key").upper()
            configured[key] = os.path.expandvars(match.group("val").strip())

    zluda_exe = os.environ.get("ZLUDA_EXE", "").strip() or configured.get("ZLUDA_EXE")
    blender_exe = os.environ.get("BLENDER_EXE", "").strip() or configured.get("BLENDER_EXE")
    return zluda_exe, blender_exe


def _candidate_zluda_wrappers() -> list[Path]:
    """Return candidate ZLUDA wrapper paths in priority order."""
    candidates: list[Path] = []

    env_wrapper = os.environ.get("CLI_ANYTHING_BLENDER_ZLUDA_WRAPPER", "").strip()
    if env_wrapper:
        candidates.append(Path(env_wrapper))

    resolved = Path(__file__).resolve()
    if len(resolved.parents) > 4:
        candidates.append(resolved.parents[4] / "zluda-local" / "blender_zluda_headless.bat")

    try:
        pkg_wrapper = resources.files("cli_anything.blender.utils").joinpath(
            "blender_zluda_headless.bat"
        )
        if pkg_wrapper.is_file():
            candidates.append(Path(str(pkg_wrapper)))
    except Exception:
        pass

    return candidates


def _find_zluda_config() -> Optional[tuple[str, str, str]]:
    """Return (wrapper_path, zluda_exe, blender_exe) on Windows when available."""
    if sys.platform != "win32":
        return None
    if os.environ.get("CLI_ANYTHING_BLENDER_USE_ZLUDA", "1").strip() == "0":
        return None

    for wrapper in _candidate_zluda_wrappers():
        if not wrapper.is_file():
            continue
        zluda_exe, blender_exe = _parse_wrapper_executables(wrapper)
        if (
            zluda_exe
            and blender_exe
            and os.path.isfile(zluda_exe)
            and os.path.isfile(blender_exe)
        ):
            return str(wrapper), zluda_exe, blender_exe

    return None


def _find_zluda_executables() -> Optional[tuple[str, str]]:
    """Return (zluda_exe, blender_exe) on Windows when ZLUDA is enabled and configured."""
    cfg = _find_zluda_config()
    return (cfg[1], cfg[2]) if cfg else None


def _find_zluda_wrapper() -> Optional[str]:
    """Return the local ZLUDA headless wrapper path on Windows when available."""
    cfg = _find_zluda_config()
    return cfg[0] if cfg else None


def _build_blender_cmd(*args: str) -> list[str]:
    """Build the argv list to invoke Blender without a cmd.exe batch intermediary.

    When ZLUDA is configured, invokes ``zluda.exe -- blender.exe <args>``
    directly via CreateProcess so paths with CMD metacharacters (e.g. ``&``)
    are never reparsed by ``cmd.exe``.
    """
    env_exec = os.environ.get("BLENDER_EXECUTABLE", "").strip()
    if env_exec and os.path.isfile(env_exec):
        return [env_exec, *args]

    zluda_pair = _find_zluda_executables()
    if zluda_pair:
        zluda_exe, blender_exe = zluda_pair
        return [zluda_exe, "--", blender_exe, *args]

    return [find_blender(), *args]


def _terminate_process_tree(proc: subprocess.Popen, job_handle: Optional[int]) -> None:
    """Terminate a subprocess and all of its descendants."""
    if sys.platform == "win32":
        import ctypes

        if job_handle:
            try:
                ctypes.windll.kernel32.TerminateJobObject(job_handle, 1)
            except Exception:
                pass
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=5,
            )
        except Exception:
            pass
    elif hasattr(os, "killpg"):
        try:
            os.killpg(proc.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        except Exception:
            pass
    try:
        proc.kill()
    except Exception:
        pass


def _close_pipes_and_wait(proc: subprocess.Popen) -> None:
    """Close subprocess pipes and wait briefly for process exit."""
    for pipe in (proc.stdout, proc.stderr):
        if pipe:
            try:
                pipe.close()
            except Exception:
                pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


def _run_subprocess(cmd: list[str], timeout: int) -> subprocess.CompletedProcess:
    """Run a command with timeout, killing the entire process tree on timeout or interrupt."""
    job_handle: Optional[int] = None
    popen_kwargs: dict = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
    }
    if sys.platform != "win32":
        popen_kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, **popen_kwargs)
    if sys.platform == "win32":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            job = kernel32.CreateJobObjectW(None, None)
            if job:
                if kernel32.AssignProcessToJobObject(job, int(proc._handle)):
                    job_handle = job
                else:
                    kernel32.CloseHandle(job)
        except Exception:
            job_handle = None

    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _terminate_process_tree(proc, job_handle)
        try:
            stdout, stderr = proc.communicate(timeout=5)
        except Exception:
            stdout, stderr = exc.stdout, exc.stderr
            _close_pipes_and_wait(proc)
        raise subprocess.TimeoutExpired(
            cmd=cmd,
            timeout=timeout,
            output=stdout,
            stderr=stderr,
        ) from exc
    except BaseException:
        _terminate_process_tree(proc, job_handle)
        _close_pipes_and_wait(proc)
        raise
    finally:
        if job_handle and sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.kernel32.CloseHandle(job_handle)
            except Exception:
                pass

    return subprocess.CompletedProcess(
        args=cmd,
        returncode=proc.returncode,
        stdout=stdout,
        stderr=stderr,
    )


def find_blender() -> str:
    """Find the Blender executable (preferring local ZLUDA wrapper on Windows).

    Resolution order:
    1. BLENDER_EXECUTABLE environment variable
    2. Local ZLUDA headless wrapper (when zluda.exe and Blender 4.4 exist)
    3. 'blender' in PATH
    4. Standard Windows Blender Foundation install paths
    """
    env_exec = os.environ.get("BLENDER_EXECUTABLE", "").strip()
    if env_exec and os.path.isfile(env_exec):
        return env_exec

    zluda_wrapper = _find_zluda_wrapper()
    if zluda_wrapper:
        return zluda_wrapper

    for name in ("blender",):
        path = shutil.which(name)
        if path:
            return path

    if sys.platform == "win32":
        candidates = sorted(
            glob.glob(r"C:\Program Files\Blender Foundation\Blender *\blender.exe"),
            reverse=True,
        )
        for candidate in candidates:
            if os.path.isfile(candidate):
                return candidate

    raise RuntimeError(
        "Blender is not installed. Install it with:\n"
        "  apt install blender   # Debian/Ubuntu\n"
        "  brew install --cask blender  # macOS"
    )


def get_version() -> str:
    """Get the installed Blender version string."""
    cmd = _build_blender_cmd("--version")
    result = _run_subprocess(cmd, timeout=10)
    return result.stdout.strip().split("\n")[0]


def render_script(
    script_path: str,
    timeout: int = 300,
) -> dict:
    """Run a bpy script using Blender headless.

    Args:
        script_path: Path to the Python script to execute
        timeout: Maximum seconds to wait

    Returns:
        Dict with stdout, stderr, return code
    """
    if not os.path.exists(script_path):
        raise FileNotFoundError(f"Script not found: {script_path}")

    cmd = _build_blender_cmd("--background", "--python", script_path)
    result = _run_subprocess(cmd, timeout=timeout)

    return {
        "command": " ".join(cmd),
        "returncode": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def render_scene_headless(
    bpy_script_content: str,
    output_path: str,
    timeout: int = 300,
) -> dict:
    """Write a bpy script to a temp file and render with Blender headless.

    Args:
        bpy_script_content: The bpy Python script as a string
        output_path: Expected output path (set in the script)
        timeout: Maximum seconds to wait

    Returns:
        Dict with output path, file size, method, blender version
    """
    with tempfile.NamedTemporaryFile(
        suffix=".py", mode="w", delete=False, prefix="blender_render_"
    ) as f:
        f.write(bpy_script_content)
        script_path = f.name

    try:
        result = render_script(script_path, timeout=timeout)

        if result["returncode"] != 0:
            raise RuntimeError(
                f"Blender render failed (exit {result['returncode']}):\n"
                f"  stderr: {result['stderr'][-500:]}"
            )

        # Verify the output file was created
        # Blender appends frame number to output path for single frames
        # e.g., /tmp/render.png becomes /tmp/render0001.png
        actual_output = output_path
        if not os.path.exists(actual_output):
            # Try with frame number suffix
            base, ext = os.path.splitext(output_path)
            for suffix in ["0001", "0000", "1"]:
                candidate = f"{base}{suffix}{ext}"
                if os.path.exists(candidate):
                    actual_output = candidate
                    break

        if not os.path.exists(actual_output):
            raise RuntimeError(
                f"Blender render produced no output file.\n"
                f"  Expected: {output_path}\n"
                f"  stdout: {result['stdout'][-500:]}"
            )

        return {
            "output": os.path.abspath(actual_output),
            "format": os.path.splitext(actual_output)[1].lstrip("."),
            "method": "blender-headless",
            "blender_version": get_version(),
            "file_size": os.path.getsize(actual_output),
        }
    finally:
        os.unlink(script_path)
