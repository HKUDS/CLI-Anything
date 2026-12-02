"""Blender backend — invoke Blender headless for rendering.

Requires: blender (system package)
    apt install blender
"""

import glob
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

_ZLUDA_EXE = r"C:\Users\USUARIO\Downloads\zluda\zluda.exe"
_DEFAULT_BLENDER_EXE = r"C:\Program Files\Blender Foundation\Blender 4.4\blender.exe"


def _find_zluda_wrapper() -> Optional[str]:
    """Return the local ZLUDA headless wrapper path on Windows when available."""
    if sys.platform != "win32":
        return None
    if os.environ.get("CLI_ANYTHING_BLENDER_USE_ZLUDA", "1").strip() == "0":
        return None
    if not (os.path.isfile(_ZLUDA_EXE) and os.path.isfile(_DEFAULT_BLENDER_EXE)):
        return None
    # Walk up from utils/blender_backend.py -> .../blender/zluda-local/blender_zluda_headless.bat
    repo_blender_dir = Path(__file__).resolve().parents[4]
    wrapper = repo_blender_dir / "zluda-local" / "blender_zluda_headless.bat"
    return str(wrapper) if wrapper.is_file() else None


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
    blender = find_blender()
    result = subprocess.run(
        [blender, "--version"],
        capture_output=True, text=True, timeout=10,
    )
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

    blender = find_blender()
    cmd = [blender, "--background", "--python", script_path]

    result = subprocess.run(
        cmd,
        capture_output=True, text=True,
        timeout=timeout,
    )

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
