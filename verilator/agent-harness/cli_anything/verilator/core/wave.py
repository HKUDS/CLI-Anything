"""Pure-Python VCD waveform inspection engine for cli-anything-verilator (nWave-like headless queries)."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class VcdSignal:
    id_code: str
    name: str
    full_path: str
    width: int
    var_type: str
    msb: int | None = None
    lsb: int | None = None


@dataclass
class VcdWaveform:
    timescale: str = "1ns"
    signals_by_path: dict[str, VcdSignal] = field(default_factory=dict)
    id_to_paths: dict[str, list[str]] = field(default_factory=dict)
    # id_code -> list of (timestamp, raw_bit_string)
    changes: dict[str, list[tuple[int, str]]] = field(default_factory=dict)
    timestamps: list[int] = field(default_factory=list)
    # Every scope path seen in the header, including scopes without signals
    scopes: set[str] = field(default_factory=set)
    start_time: int = 0
    end_time: int = 0


_VAR_RE = re.compile(
    r"^\$var\s+(?P<type>\S+)\s+(?P<width>\d+)\s+(?P<id>\S+)\s+(?P<name>\S+)"
    r"(?:\s+\[(?P<msb>-?\d+)(?::(?P<lsb>-?\d+))?\])?\s+\$end$"
)
_RANGE_SUFFIX_RE = re.compile(r"^(?P<base>[^\[]+)\[(?P<msb>-?\d+)(?::(?P<lsb>-?\d+))?\]$")
# `$end` as a whole token — `$enddefinitions` must not be split at its prefix,
# and comment text such as `backend$end` must not terminate a comment.
_END_RE = re.compile(r"(?<!\S)\$end(?=\s|$)")
# `$var <type> <width> <id_code> <reference> $end`: an id code may be any printable
# non-whitespace token, including `$end` itself.
_VAR_FIELDS_RE = re.compile(r"^\$var\s+\S+\s+\S+\s+\S+", re.IGNORECASE)


def _find_command_end(text: str, *, allow_fallback: bool = True) -> "re.Match[str] | None":
    """Locate a header command's closing `$end`.

    For `$var` the terminator is searched only after the mandatory fields, so an id
    code that is itself the token `$end` cannot be mistaken for the terminator. With
    ``allow_fallback=False`` a `$var` whose reference and closing directive are not on
    this physical line yet reports "incomplete", so header buffering can read the
    continuation; with the fallback the first `$end` token is used, so a malformed
    declaration still terminates instead of absorbing the body.
    """
    fields = _VAR_FIELDS_RE.match(text)
    if fields is not None:
        after = _END_RE.search(text, fields.end())
        if after is not None:
            return after
        if not allow_fallback:
            return None
    return _END_RE.search(text)


def parse_vcd(vcd_path: str) -> VcdWaveform:
    """Parse a standard IEEE 1364 / Verilator VCD file into an in-memory queryable structure."""
    p = Path(vcd_path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"VCD file not found: {p}")

    wf = VcdWaveform()
    scope_stack: list[str] = []
    in_header = True
    in_comment = False
    saw_vcd_header = False
    current_time = 0
    pending_vector: str | None = None

    def _tokenize_body(body_line: str) -> None:
        """Apply one chunk of VCD body text: records, timestamps, and directives."""
        nonlocal current_time, pending_vector, in_comment
        # Value changes (scalar [01xXzZ]<id>, vector b<val> <id>, real r<val> <id>)
        # and timestamps may share lines freely (`x! 1"`, `#0 0! #10 1!`);
        # tokenize independently of line boundaries so nothing is dropped.
        # Directives ($dumpvars, $end, ...) are skipped as unknown tokens and
        # `$comment` blocks are skipped through `$end`, wherever they appear.
        tokens = body_line.split()
        ti = 0
        while ti < len(tokens):
            tok = tokens[ti]
            if pending_vector is not None:
                # The id code of a wrapped vector/real record is the next declared
                # identifier token; directives and comments may intervene.
                if tok in wf.changes:
                    if not wf.timestamps:
                        wf.timestamps.append(current_time)
                    _record_change(wf.changes[tok], current_time, pending_vector)
                    pending_vector = None
                    ti += 1
                    continue
                if not tok.startswith("$"):
                    # Malformed: no id code follows the pending value
                    pending_vector = None
            if tok == "$comment":
                # Inline comment block: ignore tokens through $end; if the
                # block wraps, hand over to the line-level comment state.
                ti += 1
                while ti < len(tokens) and tokens[ti] != "$end":
                    ti += 1
                if ti < len(tokens):
                    ti += 1
                else:
                    in_comment = True
                continue
            if tok.startswith("#"):
                try:
                    current_time = int(tok[1:])
                    if not wf.timestamps or wf.timestamps[-1] != current_time:
                        wf.timestamps.append(current_time)
                except ValueError:
                    pass
                ti += 1
                continue
            first = tok[0]
            if first in "bBrR":
                val = tok[1:].lower()
                if first in "rR":
                    val = "r" + val
                if ti + 1 >= len(tokens):
                    # The id code may wrap to the next physical line
                    pending_vector = val
                    break
                nxt = tokens[ti + 1]
                if nxt in wf.changes or not nxt.startswith("$"):
                    id_code = nxt
                    ti += 2
                else:
                    # A directive or comment intervenes before the id code
                    pending_vector = val
                    ti += 1
                    continue
            elif first in "01xXzZ":
                val = first.lower()
                id_code = tok[1:]
                ti += 1
            else:
                ti += 1
                continue
            if id_code in wf.changes:
                if not wf.timestamps:
                    wf.timestamps.append(current_time)
                _record_change(wf.changes[id_code], current_time, val)

    with p.open("r", encoding="utf-8", errors="replace") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line:
                continue

            # A wrapped vector/real record's id code may itself look like a directive
            # (a legal id code can be `$comment`): bind a pending identifier before
            # line-level directive/comment handling can consume it.
            if pending_vector is not None and not in_header:
                head = line.split()
                if head and head[0] in wf.changes:
                    if not wf.timestamps:
                        wf.timestamps.append(current_time)
                    _record_change(wf.changes[head[0]], current_time, pending_vector)
                    line = " ".join(head[1:]).strip()
                    pending_vector = None

            # Comment blocks may span physical lines, and the closing `$end` may
            # share its line with subsequent records (`$end #10 1!`), which must
            # still be tokenized — resume parsing the remainder.
            while in_comment or line.startswith("$comment"):
                if in_comment:
                    body = line
                else:
                    parts = line.split(None, 1)
                    body = parts[1] if len(parts) > 1 else ""
                end_m = _END_RE.search(body)
                if end_m is None:
                    in_comment = True
                    line = ""
                    break
                in_comment = False
                line = body[end_m.end():].strip()
            if not line:
                continue

            if in_header:
                # Header declarations are whitespace-separated, may wrap lines, and
                # several may share a line. Gather each command through its closing
                # $end; `$enddefinitions` is self-terminating so a missing $end can
                # never absorb the body.
                while in_header and line:
                    # A `$var` whose id code is `$end` may still be awaiting its
                    # reference and closing directive on the next physical line: keep
                    # buffering (bounded) while the strict search finds no terminator.
                    cont = 0
                    body_line: str | None = None
                    while (
                        _find_command_end(line, allow_fallback=False) is None
                        and not line.startswith("$enddefinitions")
                    ):
                        nxt_line = next(fh, "")
                        if not nxt_line:
                            break
                        nxt = nxt_line.strip()
                        # A timestamp cannot continue a header declaration: stop buffering
                        # and hand the line to the body parser instead of absorbing body
                        # records into a malformed declaration. The cap bounds malformed
                        # input without limiting legitimately wrapped declarations, which
                        # may span several physical lines.
                        # A header comment may span lines and its body can contain
                        # anything (including `#999`), so the body escape must not fire
                        # while a `$comment` is still open.
                        comment_at = line.rfind("$comment")
                        open_comment = comment_at != -1 and _END_RE.search(
                            line, comment_at + len("$comment")
                        ) is None
                        if cont >= 32 or (
                            not open_comment and nxt.startswith("#") and nxt[1:2].isdigit()
                        ):
                            body_line = nxt
                            break
                        line = (line + " " + nxt).strip()
                        cont += 1
                    end_m = _find_command_end(line)
                    if end_m is None:
                        cmd_text, remainder = line.strip(), ""
                        if cmd_text.startswith("$enddefinitions"):
                            # Self-terminating command: keep any same-line records
                            parts = cmd_text.split(None, 1)
                            cmd_text = parts[0]
                            remainder = parts[1] if len(parts) > 1 else ""
                    else:
                        cmd_text = line[: end_m.start()].strip()
                        remainder = line[end_m.end():].strip()
                    if body_line is not None:
                        # The declaration never completed: drop it and let the body parser
                        # handle the line that ended the buffering.
                        in_header = False
                        line = body_line
                        break
                    if cmd_text.startswith("$timescale"):
                        saw_vcd_header = True
                        ts_tokens = cmd_text.split()[1:]
                        if ts_tokens:
                            wf.timescale = "".join(ts_tokens)
                    elif cmd_text.startswith("$scope"):
                        saw_vcd_header = True
                        # $scope module top $end
                        parts = cmd_text.split()
                        if len(parts) >= 3:
                            scope_stack.append(parts[2])
                            wf.scopes.add(".".join(scope_stack))
                    elif cmd_text.startswith("$upscope"):
                        if scope_stack:
                            scope_stack.pop()
                    elif cmd_text.startswith("$var"):
                        saw_vcd_header = True
                        m = _VAR_RE.match(cmd_text + " $end")
                        if m:
                            var_type = m.group("type")
                            width = int(m.group("width"))
                            id_code = m.group("id")
                            raw_name = m.group("name")
                            msb = int(m.group("msb")) if m.group("msb") else None
                            lsb = int(m.group("lsb")) if m.group("lsb") else None

                            if raw_name.startswith("\\"):
                                # Escaped references keep their complete name: the brackets
                                # belong to the identifier (`\data[7:0]`), not to a packed
                                # range suffix, so compact-range normalisation must not
                                # collapse distinct references onto the same signal.
                                pass
                            elif msb is None:
                                rm = _RANGE_SUFFIX_RE.match(raw_name)
                                if rm and rm.group("lsb") is not None:
                                    raw_name = rm.group("base")
                                    msb = int(rm.group("msb"))
                                    lsb = int(rm.group("lsb"))
                            elif lsb is None and not raw_name.endswith(f"[{msb}]"):
                                # Preserve single-bit or array element index in signal name (e.g. `$var wire 1 ! data [0] $end`)
                                raw_name = f"{raw_name}[{msb}]"

                            full_path = ".".join(scope_stack + [raw_name]) if scope_stack else raw_name
                            sig = VcdSignal(
                                id_code=id_code,
                                name=raw_name,
                                full_path=full_path,
                                width=width,
                                var_type=var_type,
                                msb=msb,
                                lsb=lsb,
                            )
                            wf.signals_by_path[full_path] = sig
                            wf.id_to_paths.setdefault(id_code, []).append(full_path)
                            wf.changes.setdefault(id_code, [])
                    elif cmd_text.startswith("$enddefinitions"):
                        saw_vcd_header = True
                        in_header = False
                    if not remainder:
                        line = ""
                        break
                    if in_header and remainder.startswith(
                        (
                            "$timescale", "$scope", "$upscope", "$var", "$enddefinitions",
                            "$date", "$version", "$comment",
                        )
                    ):
                        # Another header command follows on the same physical line
                        line = remainder
                        continue
                    # Compact writers may place records after $end on the same line
                    line = remainder
                    break
                if line:
                    _tokenize_body(line)
                continue

            _tokenize_body(line)

    if not saw_vcd_header:
        raise ValueError(
            f"File '{p}' is not a valid ASCII VCD waveform (no VCD header definitions found). "
            "If using FST format, switch to VCD via 'project trace-config --format vcd'."
        )

    if wf.timestamps:
        wf.start_time = wf.timestamps[0]
        wf.end_time = wf.timestamps[-1]
    return wf


def _record_change(change_list: list[tuple[int, str]], timestamp: int, val: str) -> None:
    if change_list and change_list[-1][0] == timestamp:
        change_list[-1] = (timestamp, val)
    else:
        change_list.append((timestamp, val))


def format_bits(raw_bits: str, width: int, radix: str = "hex") -> str:
    """Format a VCD raw bit string into hex, bin, dec, or raw."""
    if not raw_bits:
        return "x"
    if raw_bits.startswith(("r", "R")):
        return raw_bits[1:]
    norm = raw_bits.lower()
    if any(c in norm for c in ("x", "z")):
        # Pad with leading x/z or 0 according to IEEE 1364 rules
        pad_char = norm[0] if norm[0] in ("x", "z") else "0"
        padded = norm.rjust(width, pad_char)
        return f"0b{padded}" if radix != "raw" else padded

    try:
        int_val = int(norm, 2)
    except ValueError:
        return raw_bits

    if radix == "dec":
        return str(int_val)
    if radix == "bin":
        return f"0b{int_val:0{width}b}"
    if radix == "raw":
        return f"{int_val:0{width}b}"
    # Default hex
    hex_digits = max(1, (width + 3) // 4)
    return f"0x{int_val:0{hex_digits}x}"


def _value_at(changes: list[tuple[int, str]], timestamp: int) -> str:
    """Binary search the value of a signal at or before `timestamp`."""
    if not changes:
        return "x"
    lo, hi = 0, len(changes) - 1
    best = "x"
    while lo <= hi:
        mid = (lo + hi) // 2
        t, v = changes[mid]
        if t <= timestamp:
            best = v
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def resolve_signal(wf: VcdWaveform, query: str) -> VcdSignal:
    """Resolve a signal by exact path or unique suffix match."""
    if query in wf.signals_by_path:
        return wf.signals_by_path[query]
    suffix_matches = [
        sig for path, sig in wf.signals_by_path.items()
        if path.endswith("." + query) or sig.name == query
    ]
    if len(suffix_matches) == 1:
        return suffix_matches[0]
    if len(suffix_matches) > 1:
        names = [s.full_path for s in suffix_matches[:8]]
        raise ValueError(f"Ambiguous signal '{query}'. Matches: {names}")
    raise KeyError(f"Signal '{query}' not found in VCD.")


def list_hierarchy(
    vcd_path: str,
    scope_prefix: str | None = None,
    pattern: str = "*",
) -> dict[str, Any]:
    """List scopes and signals matching pattern inside a VCD file."""
    wf = parse_vcd(vcd_path)
    signals: list[dict[str, Any]] = []
    scopes: set[str] = set()

    for path, sig in sorted(wf.signals_by_path.items()):
        if scope_prefix and not (path == scope_prefix or path.startswith(scope_prefix + ".")):
            continue
        # Literal match first: fnmatch treats `arr[0]` as a character class
        if not (
            path == pattern
            or sig.name == pattern
            or fnmatch.fnmatch(path, pattern)
            or fnmatch.fnmatch(sig.name, pattern)
        ):
            continue
        if "." in path:
            scopes.add(path.rsplit(".", 1)[0])
        signals.append({
            "path": sig.full_path,
            "name": sig.name,
            "width": sig.width,
            "type": sig.var_type,
            "range": f"[{sig.msb}:{sig.lsb}]" if sig.msb is not None and sig.lsb is not None else (
                f"[{sig.msb}]" if sig.msb is not None else ""
            ),
        })

    # Keep header scopes that either own no signals or still have a matched
    # descendant; scopes whose signals were all filtered out by `pattern` must
    # not reappear through this path. Ancestor membership is accumulated in one
    # traversal so listing stays linear in the number of signal path components.
    matched_paths = {s["path"] for s in signals}
    scopes_with_signals: set[str] = set()
    scopes_with_matches: set[str] = set()
    for path in wf.signals_by_path:
        parts = path.split(".")
        for idx in range(1, len(parts)):
            ancestor = ".".join(parts[:idx])
            scopes_with_signals.add(ancestor)
            if path in matched_paths:
                scopes_with_matches.add(ancestor)
    for sc in wf.scopes:
        if scope_prefix and not (sc == scope_prefix or sc.startswith(scope_prefix + ".")):
            continue
        if sc in scopes_with_signals and sc not in scopes_with_matches:
            continue
        scopes.add(sc)

    return {
        "vcd_file": str(Path(vcd_path).resolve()),
        "timescale": wf.timescale,
        "start_time": wf.start_time,
        "end_time": wf.end_time,
        "scopes": sorted(scopes),
        "signal_count": len(signals),
        "signals": signals,
    }


def query_slice(
    vcd_path: str,
    signal_names: list[str],
    start_time: int | None = None,
    end_time: int | None = None,
    radix: str = "hex",
    max_samples: int = 1000,
) -> dict[str, Any]:
    """Extract signal values and transitions within [start_time, end_time].

    At most `max_samples` rows are returned; a full-window query on a large waveform
    would otherwise materialise one dict per event time and exhaust memory.
    """
    wf = parse_vcd(vcd_path)
    t_start = wf.start_time if start_time is None else start_time
    t_end = wf.end_time if end_time is None else end_time

    resolved = [resolve_signal(wf, name) for name in signal_names]
    if not resolved or t_end < t_start:
        # No signals, or an inverted window: emit no samples rather than a
        # valueless or out-of-window row.
        return {
            "vcd_file": str(Path(vcd_path).resolve()),
            "timescale": wf.timescale,
            "window": {"start": t_start, "end": t_end},
            "signals": [s.full_path for s in resolved],
            "sample_count": 0,
            "truncated": False,
            "samples": [],
        }

    # Collect all timestamps where any requested signal changes inside [t_start, t_end]
    event_times: set[int] = {t_start}
    for sig in resolved:
        for t, _ in wf.changes.get(sig.id_code, []):
            if t_start <= t <= t_end:
                event_times.add(t)

    sorted_times = sorted(event_times)
    limit = max(0, max_samples)
    truncated = len(sorted_times) > limit
    if truncated:
        sorted_times = sorted_times[:limit]
    samples: list[dict[str, Any]] = []
    for t in sorted_times:
        row_vals: dict[str, str] = {}
        for sig in resolved:
            raw = _value_at(wf.changes.get(sig.id_code, []), t)
            row_vals[sig.full_path] = format_bits(raw, sig.width, radix=radix)
        samples.append({
            "time": t,
            "values": row_vals,
        })

    return {
        "vcd_file": str(Path(vcd_path).resolve()),
        "timescale": wf.timescale,
        "window": {"start": t_start, "end": t_end},
        "signals": [s.full_path for s in resolved],
        "sample_count": len(samples),
        "truncated": truncated,
        "samples": samples,
    }


def find_condition(
    vcd_path: str,
    conditions: list[str],
    start_time: int | None = None,
    end_time: int | None = None,
    max_matches: int = 50,
) -> dict[str, Any]:
    """Search timestamps where all signal==value conditions hold (e.g. 'top.valid==1', 'top.state==0x3')."""
    wf = parse_vcd(vcd_path)
    t_start = wf.start_time if start_time is None else start_time
    t_end = wf.end_time if end_time is None else end_time

    parsed_conds: list[tuple[VcdSignal, str, int | float | str]] = []
    for cond in conditions:
        if "!=" in cond:
            lhs, rhs = cond.split("!=", 1)
            op = "!="
        elif "==" in cond:
            lhs, rhs = cond.split("==", 1)
            op = "=="
        elif "=" in cond:
            lhs, rhs = cond.split("=", 1)
            op = "=="
        else:
            raise ValueError(f"Invalid condition '{cond}'. Expected 'signal==value' or 'signal!=value'.")

        sig = resolve_signal(wf, lhs.strip())
        rhs_clean = rhs.strip().lower()
        if rhs_clean in ("x", "z", "'bx", "'bz"):
            target: int | float | str = rhs_clean[-1]
        elif sig.var_type == "real":
            target = float(rhs_clean.replace("_", ""))
        else:
            # Handle Verilog literals like 4'h3, 1'b1, 0x10, or decimal
            if "'h" in rhs_clean:
                target = int(rhs_clean.split("'h", 1)[1].replace("_", ""), 16)
            elif "'b" in rhs_clean:
                target = int(rhs_clean.split("'b", 1)[1].replace("_", ""), 2)
            elif "'d" in rhs_clean:
                target = int(rhs_clean.split("'d", 1)[1].replace("_", ""), 10)
            else:
                try:
                    target = int(rhs_clean.replace("_", ""), 0)
                except ValueError:
                    target = float(rhs_clean.replace("_", ""))
        parsed_conds.append((sig, op, target))

    candidate_times: list[int] = []
    if t_start <= t_end:
        candidate_times.append(t_start)
    for t in wf.timestamps:
        if t_start < t <= t_end:
            candidate_times.append(t)

    matches: list[dict[str, Any]] = []
    for t in candidate_times:
        all_ok = True
        snapshot: dict[str, str] = {}
        for sig, op, target in parsed_conds:
            raw = _value_at(wf.changes.get(sig.id_code, []), t)
            snapshot[sig.full_path] = format_bits(raw, sig.width, radix="hex")
            if isinstance(target, str):
                is_match = (not raw.startswith(("r", "R"))) and (target in raw.lower())
            elif raw.startswith(("r", "R")):
                try:
                    is_match = float(raw[1:]) == float(target)
                except ValueError:
                    is_match = False
            else:
                if any(c in raw.lower() for c in ("x", "z")):
                    is_match = False
                else:
                    try:
                        int_val = int(raw, 2)
                        is_match = int_val == target
                    except ValueError:
                        is_match = False
            if op == "!=":
                is_match = not is_match
            if not is_match:
                all_ok = False
                break
        if all_ok:
            if len(matches) >= max_matches:
                break
            matches.append({"time": t, "values": snapshot})

    return {
        "vcd_file": str(Path(vcd_path).resolve()),
        "timescale": wf.timescale,
        "conditions": conditions,
        "match_count": len(matches),
        "matches": matches,
    }


def check_x_states(
    vcd_path: str,
    timestamp: int | None = None,
    scope_prefix: str | None = None,
) -> dict[str, Any]:
    """Scan all signals (or under scope_prefix) for X/Z unknown states at a given timestamp."""
    wf = parse_vcd(vcd_path)
    target_time = wf.end_time if timestamp is None else timestamp
    x_signals: list[dict[str, Any]] = []

    for path, sig in sorted(wf.signals_by_path.items()):
        if scope_prefix and not (path == scope_prefix or path.startswith(scope_prefix + ".")):
            continue
        raw = _value_at(wf.changes.get(sig.id_code, []), target_time)
        if not raw.startswith(("r", "R")) and any(c in raw.lower() for c in ("x", "z")):
            x_signals.append({
                "path": sig.full_path,
                "width": sig.width,
                "raw_value": raw,
                "formatted": format_bits(raw, sig.width, radix="bin"),
            })

    return {
        "vcd_file": str(Path(vcd_path).resolve()),
        "timestamp": target_time,
        "timescale": wf.timescale,
        "x_signal_count": len(x_signals),
        "x_signals": x_signals,
    }
