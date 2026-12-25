"""Verilator coverage.dat parser and coverage-hole analyzer for cli-anything-verilator."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

_PCT_ESCAPE_RE = re.compile(r"%([0-9A-Fa-f]{2})")


def _dequote(value: str) -> str:
    """Decode Verilator's %XX field escaping (verilated_cov.cpp dequote()).

    Escaped bytes are reassembled before UTF-8 decoding, so a multi-byte sequence
    such as `caf%C3%A9` becomes `café` instead of two separately mis-decoded
    characters (`cafÃ©`), which would corrupt filenames and hierarchy filters.
    """
    out = bytearray()
    i = 0
    while i < len(value):
        m = _PCT_ESCAPE_RE.match(value, i)
        if m:
            out.append(int(m.group(1), 16))
            i = m.end()
            continue
        out.extend(value[i].encode("utf-8"))
        i += 1
    return out.decode("utf-8", errors="replace")


def _safe_int(value: str | None) -> int | None:
    try:
        return int(value) if value else None
    except ValueError:
        return None


def _decode_systemc_cov_row(line: str) -> dict[str, Any] | None:
    """Parse a single SystemC::Coverage-3 'C' row from Verilator coverage.dat."""
    if not line.startswith("C '"):
        return None
    try:
        quote_end = line.rfind("'")
        if quote_end <= 2:
            return None
        payload = line[3:quote_end]
        count_str = line[quote_end + 1 :].strip()
        count = int(count_str)
    except ValueError:
        return None

    # Payload consists of \x01key\x02value pairs
    fields: dict[str, str] = {}
    for item in payload.split("\x01"):
        if not item:
            continue
        if "\x02" in item:
            k, v = item.split("\x02", 1)
            fields[k] = _dequote(v)

    page_val = fields.get("page", "")
    # Verilator writes compressed keys (`t` type, `o` comment); long forms are
    # accepted for hand-written or older files.
    cov_type = fields.get("t") or fields.get(" type") or fields.get("type")
    if not cov_type and page_val:
        prefix = page_val.split("/", 1)[0]
        if prefix.startswith("v_"):
            prefix = prefix[2:]
        if prefix:
            cov_type = prefix

    return {
        "file": fields.get("f", ""),
        "line": _safe_int(fields.get("l")),
        "column": _safe_int(fields.get("n")),
        "type": cov_type or "unknown",
        "page": page_val,
        "comment": fields.get("o") or fields.get("comment", ""),
        "hier": fields.get("h", ""),
        "count": count,
    }


def parse_coverage_dat(dat_path: str) -> list[dict[str, Any]]:
    """Parse Verilator coverage.dat into structured coverage points."""
    p = Path(dat_path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Coverage data file not found: {p}")

    saw_header = False
    points: list[dict[str, Any]] = []
    for line_no, raw_line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
        s = raw_line.strip()
        if not s:
            continue
        if s.startswith("#"):
            if "SystemC::Coverage-3" in s:
                saw_header = True
            continue
        if not saw_header:
            raise ValueError(
                f"Invalid coverage file '{p}': missing '# SystemC::Coverage-3' header before line {line_no}."
            )
        row = _decode_systemc_cov_row(s)
        if row is None:
            raise ValueError(f"Malformed SystemC::Coverage-3 record at '{p}:{line_no}': {s[:80]}")
        points.append(row)

    if not saw_header:
        raise ValueError(f"Invalid coverage file '{p}': missing '# SystemC::Coverage-3' header.")
    return points


def summarize_coverage(
    dat_path: str,
    min_count: int = 1,
    module_filter: str | None = None,
) -> dict[str, Any]:
    """Compute overall and per-type coverage metrics plus uncovered holes."""
    all_points = parse_coverage_dat(dat_path)
    if not all_points:
        # A header-only file (truncated or crashed run) must never read as a clean pass
        raise ValueError(
            f"No coverage points found in '{Path(dat_path).expanduser().resolve()}'. "
            "The run may have been truncated or produced no coverage instrumentation."
        )
    points = all_points
    if module_filter:
        points = [
            pt for pt in points
            if module_filter in pt.get("hier", "") or module_filter in pt.get("file", "")
        ]

    total = len(points)
    hit = sum(1 for pt in points if pt["count"] >= min_count)
    missed = total - hit
    pct = round((hit / total) * 100.0, 2) if total > 0 else 0.0

    by_type: dict[str, dict[str, Any]] = {}
    for pt in points:
        t = pt["type"] or "unknown"
        bucket = by_type.setdefault(t, {"total": 0, "hit": 0, "missed": 0})
        bucket["total"] += 1
        if pt["count"] >= min_count:
            bucket["hit"] += 1
        else:
            bucket["missed"] += 1
    for bucket in by_type.values():
        bucket["coverage_pct"] = (
            round((bucket["hit"] / bucket["total"]) * 100.0, 2) if bucket["total"] > 0 else 0.0
        )

    holes = [pt for pt in points if pt["count"] < min_count]
    return {
        "dat_file": str(Path(dat_path).resolve()),
        "total_points": total,
        "hit_points": hit,
        "missed_points": missed,
        "coverage_pct": pct,
        "by_type": by_type,
        "holes": holes,
    }


def merge_coverage_files(
    input_files: list[str],
    output_dat: str,
) -> dict[str, Any]:
    """Merge multiple Verilator coverage.dat files via real `verilator_coverage --write`."""
    exe = shutil.which("verilator_coverage")
    if not exe:
        raise RuntimeError("verilator_coverage executable not found in PATH.")
    if not input_files:
        raise ValueError("Provide at least one input .dat file to merge.")

    resolved_inputs: list[str] = []
    for f in input_files:
        p = Path(f).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"Input coverage file not found: {p}")
        resolved_inputs.append(str(p))

    out_p = Path(output_dat).expanduser().resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    cmd = [exe, "--write", str(out_p)] + resolved_inputs
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not out_p.is_file():
        raise RuntimeError(
            f"verilator_coverage --write failed (exit {proc.returncode}): {proc.stderr.strip()}"
        )

    merged_summary = summarize_coverage(str(out_p))
    return {
        "success": True,
        "output_dat": str(out_p),
        "input_count": len(resolved_inputs),
        "inputs": resolved_inputs,
        "total_points": merged_summary["total_points"],
        "hit_points": merged_summary["hit_points"],
        "missed_points": merged_summary["missed_points"],
        "coverage_pct": merged_summary["coverage_pct"],
        "command": cmd,
    }


def annotate_coverage(
    dat_path: str,
    output_dir: str,
    min_count: int = 1,
) -> dict[str, Any]:
    """Invoke real `verilator_coverage --annotate` to produce annotated source files."""
    exe = shutil.which("verilator_coverage")
    if not exe:
        raise RuntimeError("verilator_coverage executable not found in PATH.")

    dat_p = Path(dat_path).expanduser().resolve()
    if not dat_p.is_file():
        raise FileNotFoundError(f"Coverage data file not found: {dat_p}")

    out_p = Path(output_dir).expanduser().resolve()
    out_p.mkdir(parents=True, exist_ok=True)

    cmd = [
        exe,
        "--annotate",
        str(out_p),
        "--annotate-min",
        str(min_count),
        str(dat_p),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    annotated_files = sorted(str(f) for f in out_p.glob("*") if f.is_file())
    return {
        "success": proc.returncode == 0,
        "returncode": proc.returncode,
        "output_dir": str(out_p),
        "annotated_files": annotated_files,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
        "command": cmd,
    }
