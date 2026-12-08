"""Run a sibling cli-anything harness and parse its --json output.

No imports between harness packages. Each one is a separate install, so the
only contract is the command line and its JSON.
"""

from __future__ import annotations

import json
import shutil
import subprocess

TIMEOUT = 120


class SourceError(RuntimeError):
    def __init__(self, source: str, message: str):
        super().__init__(f"{source}: {message}")
        self.source = source
        self.message = message


class PartialSource(Exception):
    """A source returned some lines but knows it left items out. pull keeps
    the lines and records the error, so the snapshot is marked incomplete."""

    def __init__(self, lines: list, message: str):
        super().__init__(message)
        self.lines = lines


# Source harnesses still in open PRs. Their HKUDS main URL fails until merged.
PENDING = {"stripe": 792, "hetzner": 794, "porkbun": 793,
           "aws-cost": None, "openai-billing": None, "github-billing": None, "vercel": None}


def install_hint(pkg: str) -> str:
    hint = f"pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory={pkg}/agent-harness"
    if pkg in PENDING:
        pr = f"PR #{PENDING[pkg]}" if PENDING[pkg] else "its PR"
        hint += (f" (not in main until {pr} merges; until then install from the PR "
                 "branch, see Install in the cli-anything-devfinance README)")
    return hint


def run_cli(exe: str, args: list[str], run=subprocess.run, which=shutil.which) -> dict:
    path = which(exe)
    if not path:
        raise SourceError(exe, "not installed. " + install_hint(exe.replace("cli-anything-", "")))
    try:
        proc = run([path, "--json", *args], capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise SourceError(exe, f"timed out after {TIMEOUT}s") from None
    except OSError as e:  # found on PATH but can't start: broken venv, bad shebang, no exec bit
        raise SourceError(exe, f"could not start {path}: {e}") from None
    try:
        data = json.loads(proc.stdout) if proc.stdout.strip() else None
    except ValueError:
        data = None
    if proc.returncode != 0:
        if isinstance(data, dict) and data.get("error"):
            raise SourceError(exe, str(data["error"]))
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or ["no output"]
        raise SourceError(exe, f"exit {proc.returncode}: {tail[0]}")
    if not isinstance(data, dict):
        raise SourceError(exe, "did not return a JSON object")
    return data
