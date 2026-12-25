"""Elaborated AST analyzer and Testbench generator powered by `verilator --json-only`."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from .session import Session
from .sim import _build_common_args, find_verilator


def _parse_loc(loc_str: str, files_map: dict[str, dict[str, str]]) -> dict[str, Any]:
    """Decode Verilator AST location string like 'e,22:36,22:38' using .tree.meta.json files table."""
    if not loc_str or "," not in loc_str:
        return {"file": None, "line": None, "column": None}
    parts = loc_str.split(",")
    file_id = parts[0]
    start_pos = parts[1] if len(parts) > 1 else "0:0"
    line_s, col_s = (start_pos.split(":") + ["0"])[:2]
    finfo = files_map.get(file_id, {})
    return {
        "file": finfo.get("realpath") or finfo.get("filename") or file_id,
        "line": int(line_s) if line_s.isdigit() else None,
        "column": int(col_s) if col_s.isdigit() else None,
    }


# SystemVerilog native integral types without explicit packed ranges (IEEE 1800).
_NATIVE_INT_WIDTHS: dict[str, int] = {
    "byte": 8,
    "shortint": 16,
    "int": 32,
    "integer": 32,
    "longint": 64,
    "time": 64,
}


_SIMPLE_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")

# Reserved words need escaped identifiers even though they match the simple form
_SV_KEYWORDS = frozenset(
    """
    accept_on alias always always_comb always_ff always_latch and assert assign assume
    automatic before begin bind bins binsof bit break buf bufif0 bufif1 byte case casex casez
    cell chandle checker class clocking cmos config const constraint context continue cover
    covergroup coverpoint cross deassign default defparam design disable dist do edge else end
    endcase endchecker endclass endclocking endconfig endfunction endgenerate endgroup
    endinterface endmodule endpackage endprimitive endprogram endproperty endspecify endsequence
    endtable endtask enum event eventually expect export extends extern final first_match for
    force foreach forever fork forkjoin function generate genvar global highz0 highz1 if iff
    ifnone ignore_bins illegal_bins implements implies import incdir include initial inout input
    inside instance int integer interconnect interface intersect join join_any join_none large
    let liblist library local localparam logic longint macromodule matches medium modport module
    nand negedge nettype new nexttime nmos nor noshowcancelled not notif0 notif1 null or output
    package packed parameter pmos posedge primitive priority program property protected pull0
    pull1 pulldown pullup pulsestyle_ondetect pulsestyle_onevent pure rand randc randcase
    randsequence rcmos real realtime ref reg reject_on release repeat restrict return rnmos rpmos
    rtran rtranif0 rtranif1 s_always s_eventually s_nexttime s_until s_until_with scalared
    sequence shortint shortreal showcancelled signed small soft solve specify specparam static
    string strong strong0 strong1 struct super supply0 supply1 sync_accept_on sync_reject_on table
    tagged task this throughout time timeprecision timeunit tran tranif0 tranif1 tri tri0 tri1
    triand trior trireg type typedef union unique unique0 unsigned until until_with untyped use
    uwire var vectored virtual void wait wait_order wand weak weak0 weak1 while wildcard wire with
    within wor xnor xor
    """.split()
)


def _sv_ident(name: str) -> str:
    """Render a SystemVerilog identifier; keywords and non-simple names must be escaped."""
    if _SIMPLE_ID_RE.match(name) and name not in _SV_KEYWORDS:
        return name
    return f"\\{name} "


def _sv_qualified(name: str) -> str:
    """Render a `pkg::type` reference, escaping each component when required.

    A package may be declared with an escaped keyword name (e.g. `package \\config ;`),
    so every component is rendered through `_sv_ident` instead of emitting the
    regex-shaped name verbatim.
    """
    return "::".join(_sv_ident(part) for part in str(name).split("::"))


def _sv_string_literal(value: str) -> str:
    """Render a SystemVerilog string literal with quotes and backslashes escaped.

    Filenames accepted by `--vcd` may legally contain `"` or `\\`; interpolating them
    verbatim would emit invalid SystemVerilog or silently change the dumped path.
    """
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


# Verilator mangles illegal identifier characters as `__XX` (e.g. `.` -> `__02e`).
_MANGLED_NAME_RE = re.compile(r"__[0-9a-fA-F]{2}")


# Dtypes that cannot carry bitwise clock/reset stimulus.
_NON_INTEGRAL_DTYPES = frozenset({"real", "realtime", "shortreal", "string", "chandle", "event"})

# A renderable type reference: an identifier, optionally package-qualified.
_TYPE_REF_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*(?:::[A-Za-z_][A-Za-z0-9_$]*)*$")


def _decl_source_name(stmt: dict[str, Any]) -> str:
    """Original source name of a declaration node.

    Verilator keeps both the source name and an internal mangled form; which of
    `name` / `origName` holds which differs across versions, so prefer the
    candidate that is not mangled.
    """
    for cand in (stmt.get("name"), stmt.get("origName")):
        if cand and not _MANGLED_NAME_RE.search(str(cand)):
            return str(cand)
    return str(stmt.get("name") or stmt.get("origName") or "")


def _collect_cells(
    stmts: list[dict[str, Any]], mod_names: dict[str, str], out: list[dict[str, str]]
) -> None:
    """Collect instance cells, including those nested in elaborated scopes (generate blocks)."""
    for st in stmts:
        if st.get("type") == "CELL":
            out.append({
                "instance": _decl_source_name(st),
                "module": mod_names.get(st.get("modp", ""), st.get("modName", "")),
            })
        for key in ("stmtsp", "bodyp", "thensp", "elsesp", "itemsp"):
            child = st.get(key)
            if isinstance(child, list) and child:
                _collect_cells(child, mod_names, out)


def _unsupported_dtype(t: dict[str, Any]) -> dict[str, Any]:
    """Type info for dtypes whose width cannot be resolved from the AST dump."""
    return {
        "type_kind": t.get("type"),
        "name": t.get("name") or t.get("keyword") or "logic",
        "range": "",
        "width": None,
        "signed": False,
        "unpacked": "",
        "unsupported": True,
    }


def _module_name_map(tree: dict[str, Any]) -> dict[str, str]:
    """Map module node addresses to names; real CELL nodes reference `modp`."""
    names: dict[str, str] = {}
    for m in tree.get("modulesp", []):
        if m.get("type") == "MODULE" and m.get("addr"):
            names[m["addr"]] = m.get("origName") or m.get("name", "")
    return names


def _build_type_map(tree: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Build a lookup map from dtype address '(O)' to resolved width, range, and keyword.

    Unpacked array dtypes are resolved through `refDTypep` to their element type;
    the unpacked dimensions are kept separately from the packed element range.
    """
    raw: dict[str, dict[str, Any]] = {}
    for misc in tree.get("miscsp", []):
        if misc.get("type") == "TYPETABLE":
            for t in misc.get("typesp", []):
                addr = t.get("addr")
                if addr:
                    raw[addr] = t

    # Packages appear alongside modules in `modulesp`; their addresses let a typedef
    # reference be qualified for enum casts.
    pkg_names: dict[str, str] = {}
    for key in ("modulesp", "packagesp"):
        for node in tree.get(key, []) or []:
            if node.get("type") == "PACKAGE" and node.get("addr"):
                pkg_names[node["addr"]] = node.get("origName") or node.get("name", "")

    def _resolve(addr: str | None, depth: int = 0) -> dict[str, Any] | None:
        t = raw.get(addr) if addr else None
        if t is None or depth > 32:
            return None
        kind = t.get("type")
        if kind is not None and kind not in (
            "BASICDTYPE",
            "PACKARRAYDTYPE",
            "UNPACKARRAYDTYPE",
            "STRUCTDTYPE",
            "UNIONDTYPE",
            "ENUMDTYPE",
            "REFDTYPE",
        ):
            # Dynamic arrays, queues, classes, ... cannot be scaffolded as packed
            # vectors; never fall through to a one-bit scalar.
            return _unsupported_dtype(t)
        if t.get("type") == "UNPACKARRAYDTYPE":
            elem = _resolve(t.get("refDTypep"), depth + 1)
            if elem is None:
                return _unsupported_dtype(t)
            return {**elem, "unpacked": t.get("declRange", "") + elem.get("unpacked", "")}
        if t.get("type") == "PACKARRAYDTYPE":
            elem = _resolve(t.get("refDTypep"), depth + 1)
            if elem is None:
                return _unsupported_dtype(t)
            decl = t.get("declRange", "")
            count = 1
            inner = decl.strip("[]")
            if ":" in inner:
                msb_s, lsb_s = inner.split(":", 1)
                try:
                    count = abs(int(msb_s) - int(lsb_s)) + 1
                except ValueError:
                    count = 1
            elem_width = elem.get("width")
            total_width = None if elem_width is None else count * elem_width
            elem_range = elem.get("range", "")
            if not elem_range and total_width is not None and total_width > 1:
                # Composite element without a dumped packed range (e.g. a packed
                # struct): flatten to the full resolved width instead of
                # emitting a declaration narrowed to the outer dimension.
                resolved_arr = {**elem, "range": f"[{total_width - 1}:0]", "width": total_width}
            else:
                resolved_arr = {
                    **elem,
                    "range": decl + elem_range,
                    # An unknown element width (e.g. struct array) stays unknown
                    "width": total_width,
                }
            if elem.get("type_kind") == "ENUMDTYPE" or elem.get("enum_type"):
                # A cast against the *element* enum type would narrow an array-typed
                # parameter value (e.g. `p::mode_t [1:0]` with a 4-bit value), silently
                # changing the elaborated configuration. No type-safe override rendering
                # exists, so the parameter is rejected instead of offering a scalar cast.
                resolved_arr["enum_type"] = None
                resolved_arr["unsupported"] = True
            return resolved_arr
        if t.get("type") == "REFDTYPE":
            # Typedef reference: size from the target, keep the typedef name
            inner = _resolve(t.get("refDTypep") or t.get("dtypep"), depth + 1)
            if inner is None:
                return _unsupported_dtype(t)
            resolved = {
                **inner,
                "name": t.get("name") or inner.get("name", "logic"),
                # Keep the resolved keyword so declarations can use a legal base
                # type even when the typedef itself is out of scope (e.g. `real`).
                "base_dtype": inner.get("base_dtype") or inner.get("name", "logic"),
            }
            if inner.get("type_kind") == "ENUMDTYPE" or inner.get("enum_type"):
                # Enum casts need a type reference that is visible in the scaffold.
                # Only a package-qualified name is guaranteed in scope: a typedef
                # declared inside the DUT module is not visible from the testbench, so
                # an unqualified reference is left unset and the parameter is rejected
                # instead of emitting an out-of-scope cast.
                inner_enum = str(inner.get("enum_type") or "")
                ref_name = t.get("name")
                pkg = pkg_names.get(t.get("classOrPackagep") or "", "")
                if "::" in inner_enum:
                    resolved["enum_type"] = inner_enum
                elif pkg and ref_name:
                    resolved["enum_type"] = f"{pkg}::{ref_name}"
                else:
                    resolved["enum_type"] = None
            return resolved
        if t.get("type") == "ENUMDTYPE":
            # Enum values are packed vectors of the base type, but a scaffold cannot
            # legally connect a plain vector to an enum port without a cast.
            inner = _resolve(t.get("refDTypep"), depth + 1)
            if inner is None:
                return _unsupported_dtype(t)
            return {
                **inner,
                "type_kind": "ENUMDTYPE",
                "name": t.get("name") or inner.get("name", "logic"),
                # Only a package-qualified enum name is visible in the scaffold; an
                # inline or module-local enum type cannot be referenced from the
                # testbench, so no cast reference is offered.
                "enum_type": t.get("name") if "::" in str(t.get("name") or "") else None,
                "unsupported": True,
            }
        if t.get("type") in ("STRUCTDTYPE", "UNIONDTYPE"):
            members = t.get("membersp", []) or []
            infos = [_resolve(m.get("dtypep"), depth + 1) for m in members]
            member_widths = [i.get("width") if i is not None else None for i in infos]
            # Verilator does not dump member sub-dtypes, so an unresolvable member
            # (or an unknown member width) means the width is unknown — never fall
            # back to a one-bit scalar.
            if (
                members
                and all(w is not None for w in member_widths)
                and t.get("packed", True) is not False
            ):
                widths = [w for w in member_widths if w is not None]
                width = max(widths) if t.get("type") == "UNIONDTYPE" else sum(widths)
                return {
                    "type_kind": t.get("type"),
                    "name": t.get("name") or t.get("keyword") or "logic",
                    "range": "",
                    "width": width,
                    "signed": False,
                    "unpacked": "",
                }
            return _unsupported_dtype(t)
        rng = t.get("range", "")
        width = 1
        if ":" in rng:
            msb_s, lsb_s = rng.split(":", 1)
            try:
                width = abs(int(msb_s) - int(lsb_s)) + 1
            except ValueError:
                width = 1
        else:
            keyword = t.get("keyword")
            # Opaque handle / event dtypes carry no integral width
            width = None if keyword in ("chandle", "event") else _NATIVE_INT_WIDTHS.get(keyword, 1)
        return {
            "type_kind": t.get("type"),
            "name": t.get("name") or t.get("keyword") or "logic",
            "range": f"[{rng}]" if rng else "",
            "width": width,
            # Verilator dumps no signedness field: unsigned variants of native
            # integral keywords are indistinguishable, so report unknown there.
            "signed": (
                bool(t["signed"])
                if "signed" in t
                else (None if t.get("keyword") in _NATIVE_INT_WIDTHS else False)
            ),
            "unpacked": "",
        }

    type_map: dict[str, dict[str, Any]] = {}
    for addr in raw:
        info = _resolve(addr)
        if info is not None:
            type_map[addr] = info
    return type_map


def generate_ast_json(session: Session) -> tuple[dict[str, Any], dict[str, Any], Path]:
    """Invoke `verilator --json-only` for the current project and return (tree_dict, meta_dict, tree_path)."""
    state = session.require_open()
    if not state.get("sources"):
        raise ValueError("Project has no RTL source files. Use 'project add-source' first.")

    exe = find_verilator()
    work_dir = Path(state.get("work_dir", "obj_dir")).expanduser().resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    top = state.get("top_module") or "top"
    tree_path = work_dir / f"V{top}.tree.json"
    meta_path = work_dir / f"V{top}.tree.meta.json"

    cmd = [
        exe,
        "--json-only",
        "--sv",
        "--timing",
        "-Wno-fatal",
        "--Mdir",
        str(work_dir),
        "--top-module",
        top,
    ]
    cmd.extend(_build_common_args(state))
    # Honor project-level flags last so they win (e.g. --no-timing)
    cmd.extend(state.get("verilator_flags", []))

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not tree_path.is_file():
        raise RuntimeError(
            f"verilator --json-only failed (exit {proc.returncode}):\n{proc.stderr.strip()}"
        )

    tree = json.loads(tree_path.read_text(encoding="utf-8"))
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {"files": {}}
    return tree, meta, tree_path


def _find_module_node(tree: dict[str, Any], module_name: str | None) -> dict[str, Any]:
    modules = [
        m for m in tree.get("modulesp", [])
        if m.get("type") == "MODULE"
    ]
    if not modules:
        raise ValueError("No MODULE nodes found in Verilator AST.")
    if not module_name:
        return modules[0]
    for m in modules:
        if m.get("name") == module_name or m.get("origName") == module_name or m.get("verilogName") == module_name:
            return m
    available = [m.get("origName") or m.get("name") for m in modules]
    raise KeyError(f"Module '{module_name}' not found in AST. Available: {available}")


def list_ast_modules(session: Session) -> dict[str, Any]:
    """List all elaborated modules, instance cells, parameters, and hierarchy levels."""
    tree, meta, tree_path = generate_ast_json(session)
    files_map = meta.get("files", {})
    mod_names = _module_name_map(tree)
    modules_out: list[dict[str, Any]] = []

    for m in tree.get("modulesp", []):
        if m.get("type") != "MODULE":
            continue
        loc = _parse_loc(m.get("loc", ""), files_map)
        cells: list[dict[str, str]] = []
        params: list[dict[str, Any]] = []
        port_count = 0
        signal_count = 0

        module_stmts = m.get("stmtsp", [])
        _collect_cells(module_stmts, mod_names, cells)
        for stmt in module_stmts:
            stype = stmt.get("type")
            if stype == "VAR":
                if stmt.get("isParam") or stmt.get("varType") in ("GPARAM", "LPARAM"):
                    val_nodes = stmt.get("valuep", [])
                    const_val = val_nodes[0].get("name") if val_nodes else None
                    params.append({
                        "name": stmt.get("origName") or stmt.get("name"),
                        "value": const_val,
                    })
                elif stmt.get("isPrimaryIO") or stmt.get("varType") == "PORT" or stmt.get("direction", "NONE") != "NONE":
                    port_count += 1
                else:
                    signal_count += 1

        modules_out.append({
            "name": m.get("name"),
            "orig_name": m.get("origName") or m.get("name"),
            "level": m.get("level"),
            "file": loc["file"],
            "line": loc["line"],
            "port_count": port_count,
            "internal_signal_count": signal_count,
            "parameters": params,
            "instances": cells,
        })

    return {
        "tree_json": str(tree_path),
        "module_count": len(modules_out),
        "modules": modules_out,
    }


def list_module_ports(session: Session, module_name: str | None = None) -> dict[str, Any]:
    """Extract all ports and evaluated parameter widths for a target module."""
    tree, meta, _ = generate_ast_json(session)
    files_map = meta.get("files", {})
    type_map = _build_type_map(tree)
    mod = _find_module_node(tree, module_name)

    ports: list[dict[str, Any]] = []
    parameters: list[dict[str, Any]] = []
    internal_signals: list[dict[str, Any]] = []

    for stmt in mod.get("stmtsp", []):
        if stmt.get("type") != "VAR":
            continue
        tinfo = type_map.get(stmt.get("dtypep", ""), {
            "name": stmt.get("dtypeName", "logic"),
            "range": "",
            "width": 1,
            "signed": False,
        })
        loc = _parse_loc(stmt.get("loc", ""), files_map)
        var_name = _decl_source_name(stmt)
        direction = stmt.get("direction", "NONE")

        if stmt.get("isParam") or stmt.get("varType") in ("GPARAM", "LPARAM"):
            val_nodes = stmt.get("valuep", [])
            const_val = val_nodes[0].get("name") if val_nodes else None
            parameters.append({
                "name": var_name,
                "var_type": stmt.get("varType", "GPARAM"),
                "dtype": tinfo["name"],
                "base_dtype": tinfo.get("base_dtype") or tinfo["name"],
                "width": tinfo.get("width"),
                "value": const_val,
                "enum_type": tinfo.get("enum_type"),
                "unsupported": bool(tinfo.get("unsupported", False)),
                "line": loc["line"],
            })
        elif direction != "NONE" or stmt.get("varType") == "PORT":
            ports.append({
                "name": var_name,
                "direction": direction,
                "dtype": tinfo["name"],
                "base_dtype": tinfo.get("base_dtype") or tinfo["name"],
                "range": tinfo["range"],
                "unpacked": tinfo.get("unpacked", ""),
                "width": tinfo.get("width"),
                "signed": tinfo["signed"],
                "unsupported": bool(tinfo.get("unsupported", False)),
                "line": loc["line"],
            })
        else:
            internal_signals.append({
                "name": var_name,
                "dtype": tinfo["name"],
                "range": tinfo["range"],
                "width": tinfo.get("width"),
                "line": loc["line"],
            })

    return {
        "module": mod.get("origName") or mod.get("name"),
        "elaborated_name": mod.get("name"),
        "parameters": parameters,
        "port_count": len(ports),
        "ports": ports,
        "internal_signal_count": len(internal_signals),
        "internal_signals": internal_signals,
    }


_UNARY_OPS: dict[str, str] = {
    "NOT": "~",
    "LOGNOT": "!",
    "REDAND": "&",
    "REDOR": "|",
    "REDXOR": "^",
    "NEGATE": "-",
}

_BINARY_OPS: dict[str, str] = {
    "EQ": "==",
    "NEQ": "!=",
    "EQCASE": "===",
    "NEQCASE": "!==",
    "LT": "<",
    "LTE": "<=",
    "GT": ">",
    "GTE": ">=",
    "LTS": "<",
    "LTES": "<=",
    "GTS": ">",
    "GTES": ">=",
    "AND": "&",
    "OR": "|",
    "XOR": "^",
    "LOGAND": "&&",
    "LOGOR": "||",
    "ADD": "+",
    "SUB": "-",
    "MUL": "*",
    "SHIFTL": "<<",
    "SHIFTR": ">>",
    "SHIFTRS": ">>>",
}


def _format_ast_expr(node: Any) -> str:
    """Format an AST expression subtree into a human-readable SystemVerilog predicate string."""
    if isinstance(node, list):
        parts = [_format_ast_expr(x) for x in node]
        parts = [p for p in parts if p]
        return ", ".join(parts)
    if not isinstance(node, dict):
        return ""
    ntype = node.get("type", "")
    if ntype in ("VARREF", "CONST"):
        return str(node.get("origName") or node.get("name") or "")
    if ntype in _UNARY_OPS:
        inner = _format_ast_expr(node.get("lhsp", []))
        return f"{_UNARY_OPS[ntype]}({inner})" if inner else _UNARY_OPS[ntype]
    if ntype in _BINARY_OPS:
        lhs = _format_ast_expr(node.get("lhsp", []))
        rhs = _format_ast_expr(node.get("rhsp", []))
        return f"({lhs} {_BINARY_OPS[ntype]} {rhs})"
    if ntype == "SEL":
        base = _format_ast_expr(node.get("fromp", []))
        lsb = _format_ast_expr(node.get("lsbp", []))
        width_str = _format_ast_expr(node.get("widthp", []))
        width_const = node.get("widthConst")
        if width_const is None and width_str:
            w_clean = width_str.strip().lower()
            try:
                if "'h" in w_clean:
                    width_const = int(w_clean.split("'h", 1)[1].replace("_", ""), 16)
                elif "'d" in w_clean:
                    width_const = int(w_clean.split("'d", 1)[1].replace("_", ""), 10)
                elif "'b" in w_clean:
                    width_const = int(w_clean.split("'b", 1)[1].replace("_", ""), 2)
                else:
                    width_const = int(w_clean.replace("_", ""), 0)
            except ValueError:
                width_const = None
        if lsb:
            if isinstance(width_const, int) and width_const > 1:
                return f"{base}[{lsb}+:{width_const}]"
            if width_str and width_const != 1:
                return f"{base}[{lsb}+:{width_str}]"
            return f"{base}[{lsb}]"
        return base
    if ntype == "CONCAT":
        lhs = _format_ast_expr(node.get("lhsp", []))
        rhs = _format_ast_expr(node.get("rhsp", []))
        return f"{{{lhs}, {rhs}}}"
    if ntype == "COND":
        c = _format_ast_expr(node.get("condp", []))
        t = _format_ast_expr(node.get("thenp", []))
        e = _format_ast_expr(node.get("elsep", []))
        return f"({c} ? {t} : {e})"
    # Fallback: join any formatted child expressions or VARREF names
    sub_parts: list[str] = []
    for k in ("lhsp", "rhsp", "fromp", "exprp", "condp"):
        if k in node:
            s = _format_ast_expr(node[k])
            if s:
                sub_parts.append(s)
    if sub_parts:
        return f"{ntype.lower()}({', '.join(sub_parts)})"
    refs = sorted({r.get("name", "") for r in _collect_varrefs(node) if r.get("name")})
    return ",".join(refs) if refs else "..."


def _collect_varrefs_outside_pins(node: Any) -> list[dict[str, Any]]:
    """Collect VARREFs in an expression, skipping call argument lists (`pinsp`).

    Direct lvalue targets and operand reads must be separated from writes/reads
    performed by calls nested in index or operand expressions.
    """
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if node.get("type") == "VARREF":
            found.append(node)
        for key, value in node.items():
            if key == "pinsp":
                continue
            if isinstance(value, (dict, list)):
                found.extend(_collect_varrefs_outside_pins(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_collect_varrefs_outside_pins(item))
    return found


def _collect_call_refs(node: Any) -> list[dict[str, Any]]:
    """Collect VARREFs from call arguments (`pinsp`) nested anywhere in an expression.

    Each reference is returned once: a nested call's arguments already appear
    inside the enclosing call's pin subtree, so descendant pins are not re-walked
    as separate calls.
    """
    found: list[dict[str, Any]] = []
    seen: set[int] = set()

    def _walk(n: Any) -> None:
        if isinstance(n, dict):
            pins = n.get("pinsp")
            if isinstance(pins, list) and pins:
                for ref in _collect_varrefs(pins):
                    if id(ref) not in seen:
                        seen.add(id(ref))
                        found.append(ref)
            for v in n.values():
                if isinstance(v, (dict, list)):
                    _walk(v)
        elif isinstance(n, list):
            for item in n:
                _walk(item)

    _walk(node)
    return found


def _collect_varrefs(node: Any, access_filter: str | None = None) -> list[dict[str, Any]]:
    """Recursively collect VARREF nodes inside an AST subtree."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if node.get("type") == "VARREF":
            acc = node.get("access", "RD")
            if access_filter is None or acc == access_filter:
                found.append(node)
        for v in node.values():
            if isinstance(v, (dict, list)):
                found.extend(_collect_varrefs(v, access_filter=access_filter))
    elif isinstance(node, list):
        for item in node:
            found.extend(_collect_varrefs(item, access_filter=access_filter))
    return found


def trace_signal_drivers_and_loads(
    session: Session,
    signal_name: str,
    module_name: str | None = None,
) -> dict[str, Any]:
    """Trace all AST driver statements (WR) and load references (RD) for a signal (nTrace active driver/load equivalent)."""
    tree, meta, _ = generate_ast_json(session)
    files_map = meta.get("files", {})
    type_map = _build_type_map(tree)
    mod_names = _module_name_map(tree)

    target_modules = (
        [_find_module_node(tree, module_name)]
        if module_name
        else [m for m in tree.get("modulesp", []) if m.get("type") == "MODULE"]
    )

    drivers: list[dict[str, Any]] = []
    loads: list[dict[str, Any]] = []
    signal_meta: dict[str, Any] | None = None

    # Match references by declaration identity when the dump provides it, so a task
    # formal or block-local variable shadowing the traced signal is not conflated.
    decl_addrs = {
        st.get("addr")
        for mod in target_modules
        for st in mod.get("stmtsp", [])
        if st.get("type") == "VAR"
        and (st.get("origName") == signal_name or st.get("name") == signal_name)
        and st.get("addr")
    }

    def _read_refs(nodes: Any) -> list[dict[str, Any]]:
        """Read-side references: plain reads plus inout (`RW`) actuals."""
        return [r for r in _collect_varrefs(nodes) if r.get("access", "RD") in ("RD", "RW")]

    def _is_target(ref: dict[str, Any]) -> bool:
        """True when a VARREF refers to the traced declaration.

        Declaration identity (`varp` against the selected declaration addresses)
        decides whenever the dump provides it: a declaration whose source name
        differs from its internal name (escaped identifiers) stays traceable by
        either spelling, while a shadowing declaration is still excluded. Name
        matching is only the fallback for dumps without identity links.
        """
        varp = ref.get("varp")
        if decl_addrs and varp:
            return varp in decl_addrs
        return ref.get("name") == signal_name

    def _classify_call_arg_writes(
        nodes: Any, st: dict[str, Any], mod_label: str, proc_kind: str, cond_stack: list[str]
    ) -> None:
        """Record writes performed through output/inout arguments of calls in expressions.

        Reads inside call arguments are already collected by the surrounding
        expression scan; only the write side needs explicit classification.
        """
        for ref in _collect_call_refs(nodes):
            if not _is_target(ref) or ref.get("access", "RD") not in ("WR", "RW"):
                continue
            loc = _parse_loc(st.get("loc", ""), files_map)
            drivers.append({
                "module": mod_label,
                "assign_type": "CALL_ARG_OUT",
                "process": proc_kind,
                "rhs_signals": [str(st.get("name") or st.get("type") or "call")],
                "guard_conditions": list(cond_stack),
                "file": loc["file"],
                "line": loc["line"],
                "column": loc["column"],
            })

    def _walk_stmts(
        stmts: list[dict[str, Any]],
        mod_label: str,
        proc_kind: str,
        cond_stack: list[str],
    ) -> None:
        for st in stmts:
            stype = st.get("type", "")
            if stype == "ALWAYS":
                kw = st.get("keyword", "always")
                # Verilator <=5.03x nests SENTREEs under "sensesp"; newer releases use "sentreep"
                for sentree in (st.get("sentreep") or st.get("sensesp") or []):
                    for senitem in sentree.get("sensesp", []):
                        edge_type = senitem.get("edgeType", "ANY")
                        for r in _read_refs(senitem.get("sensp", [])):
                            if _is_target(r):
                                loc = _parse_loc(r.get("loc") or senitem.get("loc", ""), files_map)
                                loads.append({
                                    "module": mod_label,
                                    "kind": "sensitivity",
                                    "process": kw,
                                    "target": f"@({edge_type.lower()} {signal_name})",
                                    "file": loc["file"],
                                    "line": loc["line"],
                                })
                _walk_stmts(st.get("stmtsp", []), mod_label, kw, cond_stack)
            elif stype in ("INITIAL", "INITIALSTATIC", "FINAL"):
                _walk_stmts(st.get("stmtsp", []), mod_label, stype.lower(), cond_stack)
            elif stype == "BEGIN":
                _walk_stmts(st.get("stmtsp", []), mod_label, proc_kind, cond_stack)
            elif stype == "IF":
                expr_str = _format_ast_expr(st.get("condp", [])) or "..."
                cond_desc = f"if({expr_str})"
                # Check if signal is read in IF condition itself
                for r in _read_refs(st.get("condp", [])):
                    if _is_target(r):
                        loc = _parse_loc(st.get("loc", ""), files_map)
                        loads.append({
                            "module": mod_label,
                            "kind": "branch_condition",
                            "process": proc_kind,
                            "target": cond_desc,
                            "file": loc["file"],
                            "line": loc["line"],
                        })
                _classify_call_arg_writes(st.get("condp", []), st, mod_label, proc_kind, cond_stack)
                _walk_stmts(st.get("thensp", []), mod_label, proc_kind, cond_stack + [cond_desc])
                if st.get("elsesp"):
                    _walk_stmts(st.get("elsesp", []), mod_label, proc_kind, cond_stack + [f"else !({expr_str})"])
            elif stype == "CASE":
                case_expr = _format_ast_expr(st.get("exprp", [])) or "..."
                _classify_call_arg_writes(st.get("exprp", []), st, mod_label, proc_kind, cond_stack)
                for r in _read_refs(st.get("exprp", [])):
                    if _is_target(r):
                        loc = _parse_loc(st.get("loc", ""), files_map)
                        loads.append({
                            "module": mod_label,
                            "kind": "case_select",
                            "process": proc_kind,
                            "target": f"case({case_expr})",
                            "file": loc["file"],
                            "line": loc["line"],
                        })
                for item in st.get("itemsp", []):
                    item_cond = _format_ast_expr(item.get("condsp", [])) or "default"
                    # One-hot case(1'b1) styles read the selector through item conditions
                    _classify_call_arg_writes(item.get("condsp", []), st, mod_label, proc_kind, cond_stack)
                    for r in _read_refs(item.get("condsp", [])):
                        if _is_target(r):
                            loc = _parse_loc(st.get("loc", ""), files_map)
                            loads.append({
                                "module": mod_label,
                                "kind": "case_item",
                                "process": proc_kind,
                                "target": f"case({case_expr})=={item_cond}",
                                "file": loc["file"],
                                "line": loc["line"],
                            })
                    _walk_stmts(item.get("stmtsp", []), mod_label, proc_kind, cond_stack + [f"case({case_expr})=={item_cond}"])
            elif stype in ("WHILE", "LOOP", "REPEAT"):
                if st.get("precondsp"):
                    _walk_stmts(st.get("precondsp", []), mod_label, proc_kind, cond_stack)
                loop_cond_nodes = st.get("condp", []) or st.get("countp", [])
                loop_cond_str = _format_ast_expr(loop_cond_nodes) if loop_cond_nodes else ""
                loop_desc = f"{stype.lower()}({loop_cond_str})" if loop_cond_str else stype.lower()
                _classify_call_arg_writes(loop_cond_nodes, st, mod_label, proc_kind, cond_stack)
                for r in _read_refs(loop_cond_nodes):
                    if _is_target(r):
                        loc = _parse_loc(st.get("loc", ""), files_map)
                        loads.append({
                            "module": mod_label,
                            "kind": "loop_condition",
                            "process": proc_kind,
                            "target": loop_desc,
                            "file": loc["file"],
                            "line": loc["line"],
                        })
                new_stack = cond_stack + ([loop_desc] if loop_cond_str else [])
                _walk_stmts(st.get("stmtsp", []), mod_label, proc_kind, new_stack)
                if st.get("bodyp"):
                    _walk_stmts(st.get("bodyp", []), mod_label, proc_kind, new_stack)
                if st.get("incsp"):
                    _walk_stmts(st.get("incsp", []), mod_label, proc_kind, new_stack)
            elif stype == "LOOPTEST":
                test_expr = _format_ast_expr(st.get("condp", [])) or "..."
                _classify_call_arg_writes(st.get("condp", []), st, mod_label, proc_kind, cond_stack)
                for r in _read_refs(st.get("condp", [])):
                    if _is_target(r):
                        loc = _parse_loc(st.get("loc", ""), files_map)
                        loads.append({
                            "module": mod_label,
                            "kind": "loop_condition",
                            "process": proc_kind,
                            "target": f"loop_while({test_expr})",
                            "file": loc["file"],
                            "line": loc["line"],
                        })
            elif stype in ("ASSIGN", "ASSIGNDLY", "ASSIGNW"):
                # Classify explicitly by access direction: inout (`RW`) actuals are both
                # written and read, and write-only references must never count as loads.
                # References inside call argument lists are classified separately so a
                # call's output write is not also reported as a direct assignment target.
                lhs_direct = _collect_varrefs_outside_pins(st.get("lhsp", []))
                rhs_direct = _collect_varrefs_outside_pins(st.get("rhsp", []))
                lhs_wr_refs = [r for r in lhs_direct if r.get("access", "RD") in ("WR", "RW")]
                if not lhs_wr_refs and lhs_direct and not any("access" in r for r in lhs_direct):
                    # Dumps without access annotations: treat LHS references as writes
                    lhs_wr_refs = lhs_direct
                lhs_rd_refs = [r for r in lhs_direct if r.get("access", "RD") in ("RD", "RW")]
                rhs_refs = [r for r in rhs_direct if r.get("access", "RD") in ("RD", "RW")]
                call_arg_refs = _collect_call_refs([st.get("lhsp", []), st.get("rhsp", [])])
                call_arg_reads = [r for r in call_arg_refs if r.get("access", "RD") in ("RD", "RW")]
                # Call-argument reads are still dependencies of the assignment, so they
                # belong in the driver's source signals (fan-in) even though they are
                # classified as call arguments rather than direct operand reads.
                rhs_call_read_names = {
                    r.get("name", "")
                    for r in _collect_call_refs(st.get("rhsp", []))
                    if r.get("access", "RD") in ("RD", "RW")
                }
                lhs_names = sorted({r.get("name", "") for r in lhs_wr_refs})
                lhs_rd_names = sorted({r.get("name", "") for r in lhs_rd_refs})
                rhs_names = sorted({r.get("name", "") for r in rhs_refs} | rhs_call_read_names)
                loc = _parse_loc(st.get("loc", ""), files_map)

                # Verilator rewrites a single-statement if/else into an assignment
                # whose RHS root is a COND; surface that condition as a guard.
                assign_guards = list(cond_stack)
                rhs_root = st.get("rhsp") or []
                if (
                    isinstance(rhs_root, list)
                    and rhs_root
                    and isinstance(rhs_root[0], dict)
                    and rhs_root[0].get("type") == "COND"
                ):
                    cond_str = _format_ast_expr(rhs_root[0].get("condp", []))
                    if cond_str:
                        assign_guards.append(f"cond({cond_str})")

                # Calls nested in the assignment expressions can write through
                # output/inout arguments
                _classify_call_arg_writes(
                    [st.get("lhsp", []), st.get("rhsp", [])], st, mod_label, proc_kind, assign_guards
                )

                if any(_is_target(r) for r in lhs_wr_refs):
                    drivers.append({
                        "module": mod_label,
                        "assign_type": stype,
                        "process": proc_kind,
                        "rhs_signals": rhs_names,
                        "guard_conditions": list(assign_guards),
                        "file": loc["file"],
                        "line": loc["line"],
                        "column": loc["column"],
                    })
                if any(_is_target(r) for r in rhs_refs):
                    loads.append({
                        "module": mod_label,
                        "kind": "assign_rhs",
                        "process": proc_kind,
                        "drives_lhs": lhs_names,
                        "guard_conditions": list(assign_guards),
                        "file": loc["file"],
                        "line": loc["line"],
                    })
                if any(_is_target(r) for r in lhs_rd_refs):
                    loads.append({
                        "module": mod_label,
                        "kind": "assign_lhs_index",
                        "process": proc_kind,
                        "drives_lhs": lhs_names,
                        "guard_conditions": list(assign_guards),
                        "file": loc["file"],
                        "line": loc["line"],
                    })
                for ref in call_arg_reads:
                    if not _is_target(ref):
                        continue
                    loads.append({
                        "module": mod_label,
                        "kind": "call_arg",
                        "process": proc_kind,
                        "target": str(st.get("name") or stype),
                        "file": loc["file"],
                        "line": loc["line"],
                    })
            elif stype == "CELL":
                inst_name = _decl_source_name(st)
                sub_mod = mod_names.get(st.get("modp", ""), st.get("modName", ""))
                for pin in st.get("pinsp", []):
                    pin_name = pin.get("name", "")
                    loc = _parse_loc(pin.get("loc", ""), files_map)
                    for ref in _collect_varrefs(pin.get("exprp", [])):
                        if _is_target(ref):
                            access = ref.get("access", "RD")
                            # Bidirectional (RW) pins both drive and read the net
                            if access in ("WR", "RW"):
                                drivers.append({
                                    "module": mod_label,
                                    "assign_type": "CELL_PIN_OUT",
                                    "process": f"instance {inst_name} ({sub_mod}).{pin_name}",
                                    "rhs_signals": [f"{inst_name}.{pin_name}"],
                                    "guard_conditions": [],
                                    "file": loc["file"],
                                    "line": loc["line"],
                                    "column": loc["column"],
                                })
                            if access in ("RD", "RW"):
                                loads.append({
                                    "module": mod_label,
                                    "kind": "cell_pin_in",
                                    "process": f"instance {inst_name} ({sub_mod})",
                                    "target": f"{inst_name}.{pin_name}",
                                    "file": loc["file"],
                                    "line": loc["line"],
                                })
            else:
                for child_key in ("stmtsp", "bodyp", "thensp", "elsesp", "itemsp"):
                    child_val = st.get(child_key)
                    if isinstance(child_val, list) and child_val:
                        _walk_stmts(child_val, mod_label, proc_kind, cond_stack)
                # System tasks ($display/$write/...) and assertions carry their
                # operand reads in expression keys rather than statement lists.
                for expr_key in ("fmtp", "exprsp", "argsp", "condp"):
                    expr_val = st.get(expr_key)
                    if not (isinstance(expr_val, list) and expr_val):
                        continue
                    for r in _read_refs(expr_val):
                        if _is_target(r):
                            loc = _parse_loc(st.get("loc", ""), files_map)
                            loads.append({
                                "module": mod_label,
                                "kind": "system_task",
                                "process": proc_kind,
                                "target": st.get("name") or stype,
                                "file": loc["file"],
                                "line": loc["line"],
                            })
                # Calls nested in these expression keys can write through output args
                for expr_key in ("fmtp", "exprsp", "argsp", "condp"):
                    expr_val = st.get(expr_key)
                    if isinstance(expr_val, list) and expr_val:
                        _classify_call_arg_writes(expr_val, st, mod_label, proc_kind, cond_stack)
                # Task calls carry their actual arguments in `pinsp`; classify the
                # references by access direction so task boundaries keep fan-in/out.
                pins = st.get("pinsp")
                if isinstance(pins, list) and pins:
                    for r in _collect_varrefs(pins):
                        if not _is_target(r):
                            continue
                        loc = _parse_loc(st.get("loc", ""), files_map)
                        access = r.get("access", "RD")
                        if access in ("WR", "RW"):
                            drivers.append({
                                "module": mod_label,
                                "assign_type": "TASK_ARG_OUT",
                                "process": proc_kind,
                                "rhs_signals": [str(st.get("name") or stype)],
                                "guard_conditions": list(cond_stack),
                                "file": loc["file"],
                                "line": loc["line"],
                                "column": loc["column"],
                            })
                        if access in ("RD", "RW"):
                            loads.append({
                                "module": mod_label,
                                "kind": "task_arg",
                                "process": proc_kind,
                                "target": st.get("name") or stype,
                                "file": loc["file"],
                                "line": loc["line"],
                            })

    for mod in target_modules:
        mod_label = mod.get("origName") or mod.get("name", "")
        for stmt in mod.get("stmtsp", []):
            if stmt.get("type") == "VAR" and (stmt.get("origName") == signal_name or stmt.get("name") == signal_name):
                tinfo = type_map.get(stmt.get("dtypep", ""), {"name": "logic", "range": "", "width": 1})
                loc = _parse_loc(stmt.get("loc", ""), files_map)
                signal_meta = {
                    "name": signal_name,
                    "module": mod_label,
                    "direction": stmt.get("direction", "NONE"),
                    "dtype": tinfo["name"],
                    "range": tinfo["range"],
                    "width": tinfo.get("width"),
                    "decl_file": loc["file"],
                    "decl_line": loc["line"],
                }
        _walk_stmts(mod.get("stmtsp", []), mod_label, "module_top", [])

    if signal_meta is None and not drivers and not loads:
        raise KeyError(f"Signal '{signal_name}' not found in AST.")

    return {
        "signal": signal_meta or {"name": signal_name},
        "driver_count": len(drivers),
        "drivers": drivers,
        "load_count": len(loads),
        "loads": loads,
    }


def generate_testbench_scaffold(
    session: Session,
    module_name: str | None = None,
    output_path: str | None = None,
    vcd_name: str | None = None,
) -> dict[str, Any]:
    """Generate a ready-to-compile SystemVerilog testbench scaffold from the elaborated AST port table."""
    state = session.require_open()
    resolved_vcd = vcd_name or state.get("trace", {}).get("file") or "sim.vcd"
    port_info = list_module_ports(session, module_name=module_name)
    dut_name = port_info["module"]
    tb_name = f"tb_{dut_name}"
    # Module names may be escaped identifiers (e.g. `\soc.block `)
    dut_ident = _sv_ident(dut_name)
    tb_ident = _sv_ident(tb_name)
    ports = port_info["ports"]

    # Detect clock and reset ports heuristically (prefer exact/primary names over clk_en / rst_done).
    # Clock stimulus toggles with `~`, so only scalar integral inputs qualify: unpacked arrays,
    # unsupported dtypes, unknown widths, and non-integral dtypes (real, string, chandle, event)
    # can never be clock/reset control ports.
    def _control_capable(p: dict[str, Any]) -> bool:
        if p["direction"] != "INPUT" or p.get("unpacked") or p.get("unsupported"):
            return False
        if p.get("width") is None:
            return False
        dtype = str(p.get("base_dtype") or p.get("dtype") or "").lower()
        return dtype not in _NON_INTEGRAL_DTYPES

    in_one_bit = [p["name"] for p in ports if _control_capable(p) and p.get("width", 1) == 1]
    in_all = [p["name"] for p in ports if _control_capable(p)]
    clk_candidates = in_one_bit or in_all
    clk_port = (
        next((n for n in clk_candidates if n.lower() in ("clk", "clock", "i_clk", "clk_i", "aclk", "pclk", "hclk", "s_axi_aclk")), None)
        or next((n for n in clk_candidates if re.search(r"(?:^|_)(?:a|p|h|sys|core)?(?:clk|clock)(?:_i)?$", n.lower())), None)
        or next((n for n in clk_candidates if ("clk" in n.lower() or "clock" in n.lower()) and not re.search(r"(?:en|enable|gate|div|sel|mux|ok|good|valid)", n.lower())), None)
        or next((n for n in in_all if "clk" in n.lower() or "clock" in n.lower()), None)
    )
    rst_candidates = [n for n in (in_one_bit or in_all) if n != clk_port]
    rst_port = (
        next((n for n in rst_candidates if n.lower() in ("rst", "rst_n", "reset", "reset_n", "rstn", "resetn", "aresetn", "presetn", "hresetn", "i_rst", "i_rst_n", "rst_i", "rst_ni")), None)
        or next((n for n in rst_candidates if re.search(r"(?:^|_)(?:a|p|h|sys|core)?(?:rst|reset)_?n?(?:_i|i)?$", n.lower())), None)
        or next((n for n in in_all if n != clk_port and ("rst" in n.lower() or "reset" in n.lower())), None)
    )
    rst_active_low = bool(
        rst_port
        and re.search(
            r"(?:^n_?(?:rst|reset)|(?:rst|reset)_?n(?:$|_|i$)|_ni?$)",
            rst_port.lower(),
        )
    )

    lines: list[str] = [
        "`timescale 1ns/1ps",
        f"// Auto-generated by cli-anything-verilator from elaborated AST of '{dut_name}'",
        f"module {tb_ident};",
        "",
        "    // ── Port Declarations (widths resolved by Verilator elaboration) ──",
    ]

    for p in ports:
        pname = p["name"]
        ident = _sv_ident(pname)
        if p.get("unsupported"):
            raise ValueError(
                f"Port '{pname}' uses dtype '{p.get('dtype')}' which cannot be scaffolded as a "
                "packed vector. Declare it with a typedef or connect it manually."
            )
        base_dtype = p.get("base_dtype") or p.get("dtype")
        if base_dtype in ("real", "realtime", "shortreal"):
            # Real-valued ports keep their base dtype (a typedef name may be out of
            # scope in the scaffold); a logic declaration cannot represent
            # fractional stimulus or observations.
            urng = f" {p['unpacked']}" if p.get("unpacked") else ""
            if p["direction"] == "INPUT":
                init_v = "'{default: 0.0}" if p.get("unpacked") else "0.0"
                lines.append(f"    {base_dtype} {ident}{urng} = {init_v};")
            else:
                lines.append(f"    {base_dtype} {ident}{urng};")
            continue
        if base_dtype == "string":
            # String ports need a string variable; a one-bit logic connection can
            # neither supply nor observe string values.
            urng = f" {p['unpacked']}" if p.get("unpacked") else ""
            if p["direction"] == "INPUT":
                init_v = "'{default: \"\"}" if p.get("unpacked") else '""'
                lines.append(f"    string {ident}{urng} = {init_v};")
            else:
                lines.append(f"    string {ident}{urng};")
            continue
        if base_dtype in ("chandle", "event"):
            # Opaque handle / event variables: a logic declaration can never connect
            # to these ports.
            urng = f" {p['unpacked']}" if p.get("unpacked") else ""
            if base_dtype == "chandle":
                if p["direction"] == "INPUT":
                    init_v = "'{default: null}" if p.get("unpacked") else "null"
                    lines.append(f"    chandle {ident}{urng} = {init_v};")
                else:
                    lines.append(f"    chandle {ident}{urng};")
            else:
                lines.append(f"    event {ident}{urng};")
            continue
        rng = p["range"]
        if not rng and p.get("width", 1) > 1:
            # Native integral dtypes (int/integer) carry no explicit packed range;
            # synthesize one from the elaborated width so stimulus is not truncated.
            rng = f"[{p['width'] - 1}:0]"
        rng_s = f" {rng}" if rng else ""
        urng = f" {p['unpacked']}" if p.get("unpacked") else ""
        if pname == clk_port:
            lines.append(f"    logic{rng_s} {ident} = 0;")
        elif pname == rst_port:
            init_v = "0" if rst_active_low else "1"
            lines.append(f"    logic{rng_s} {ident} = {init_v};")
        elif p["direction"] == "INPUT":
            init_v = "'{default: '0}" if p.get("unpacked") else "'0"
            lines.append(f"    logic{rng_s} {ident}{urng} = {init_v};")
        else:
            lines.append(f"    logic{rng_s} {ident}{urng};")

    clk_ident = _sv_ident(clk_port) if clk_port else None
    rst_ident = _sv_ident(rst_port) if rst_port else None
    if clk_port:
        lines.extend([
            "",
            "    // ── Clock Generation (100 MHz / 10ns period) ──",
            f"    always #5 {clk_ident} = ~{clk_ident};",
        ])

    proj_params = state.get("parameters", {})
    top_mod_name = state.get("top_module") or "top"
    is_top_dut = (module_name is None) or (dut_name == top_mod_name)
    param_overrides: list[tuple[str, str]] = []
    seen_params: set[str] = set()
    for p in port_info.get("parameters", []):
        if p.get("var_type") == "LPARAM":
            continue
        pname = p["name"]
        # Enum parameters need an explicit cast (SystemVerilog forbids implicit
        # integral→enum assignment); other unsupported dtypes cannot be overridden at
        # all. An override is never dropped: the evaluated value may differ from the
        # source default, and omitting it would instantiate a differently configured DUT.
        type_ref = p.get("enum_type")
        if type_ref and not _TYPE_REF_RE.match(str(type_ref)):
            type_ref = None
        param_unsupported = bool(p.get("unsupported"))

        def _override_value(val: str) -> str:
            if type_ref:
                return f"{_sv_qualified(type_ref)}'({val})"
            if param_unsupported:
                raise ValueError(
                    f"Parameter '{pname}' uses dtype '{p.get('dtype')}' whose override cannot be "
                    "rendered type-safely in a scaffold. Instantiate the DUT manually or wrap it "
                    "in a module that exposes a plain integral parameter."
                )
            return val

        if is_top_dut and pname in proj_params:
            param_overrides.append((pname, _override_value(str(proj_params[pname]))))
            seen_params.add(pname)
        elif p.get("value") is not None:
            raw_v = str(p["value"])
            v_clean = raw_v.lower()
            # Render literals with the resolved base dtype (a typedef name may hide `string`/`int`)
            param_dtype = p.get("base_dtype") or p.get("dtype")
            if param_dtype == "string":
                # Verilator dumps string constants with escaped outer quotes; keep
                # inner escapes intact so literals stay valid SystemVerilog.
                if raw_v.startswith('\\"') and raw_v.endswith('\\"') and len(raw_v) > 3:
                    body = raw_v[2:-2]
                elif raw_v.startswith('"') and raw_v.endswith('"') and len(raw_v) > 1:
                    body = raw_v[1:-1]
                else:
                    body = raw_v
                val_str = '"' + body + '"'
            elif param_dtype in ("int", "integer") and v_clean.startswith("32'sh"):
                try:
                    val_str = str(int(v_clean.split("'sh", 1)[1].replace("_", ""), 16))
                except ValueError:
                    val_str = raw_v
            else:
                val_str = raw_v
            param_overrides.append((pname, _override_value(val_str)))
            seen_params.add(pname)

    if is_top_dut and not port_info.get("parameters"):
        for k, v in proj_params.items():
            if k not in seen_params:
                param_overrides.append((k, str(v)))

    param_clause = (
        " #(" + ", ".join(f".{_sv_ident(k)}({v})" for k, v in param_overrides) + ")"
        if param_overrides
        else ""
    )

    # The instance identifier must not collide with any generated signal name
    # (a legal port may be called `dut`), nor with the module identifiers.
    used_idents = {_sv_ident(p["name"]) for p in ports} | {str(p["name"]) for p in ports}
    used_idents |= {tb_ident, dut_ident}
    inst_name = "dut"
    if inst_name in used_idents:
        suffix = 1
        while f"dut_inst{suffix}" in used_idents:
            suffix += 1
        inst_name = f"dut_inst{suffix}"

    lines.extend([
        "",
        "    // ── DUT Instantiation ──",
        f"    {dut_ident}{param_clause} {inst_name} (",
    ])
    for idx, p in enumerate(ports):
        comma = "," if idx < len(ports) - 1 else ""
        ident = _sv_ident(p["name"])
        lines.append(f"        .{ident} ({ident}){comma}")
    lines.append("    );")

    lines.extend([
        "",
        "    // ── Stimulus & Waveform Dump ──",
        "    initial begin",
        f"        $dumpfile({_sv_string_literal(resolved_vcd)});",
        f"        $dumpvars(0, {tb_ident});",
    ])
    if rst_port:
        release_v = "1" if rst_active_low else "0"
        lines.append(f"        #20 {rst_ident} = {release_v};")
    if clk_port:
        lines.append(f"        repeat (10) @(posedge {clk_ident});")
    else:
        lines.append("        #100;")
    lines.extend([
        f"        $display({_sv_string_literal(f'TB_SCAFFOLD_DONE: {tb_name} finished at t=%0t')}, $time);",
        "        $finish;",
        "    end",
        "endmodule",
        "",
    ])

    sv_code = "\n".join(lines)
    written_path = None
    if output_path:
        out_p = Path(output_path).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(sv_code, encoding="utf-8")
        written_path = str(out_p)

    return {
        "dut_module": dut_name,
        "tb_module": tb_name,
        "clock_port": clk_port,
        "reset_port": rst_port,
        "port_count": len(ports),
        "output_path": written_path,
        "sv_code": sv_code,
    }
