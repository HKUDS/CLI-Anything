"""LibreOffice CLI - Calc (spreadsheet) module."""

from typing import Dict, Any, List, Optional

from cli_anything.libreoffice.utils.odf_utils import (
    NAMED_EXPRESSION_REF_ATTRS, normalize_formula, referenced_sheets,
    rename_sheet_refs,
)


def _named_expression_lists(project: Dict[str, Any]):
    """Yield (owner_label, list) for global and sheet-local named ranges."""
    yield "global name", project.get("named_expressions") or []
    for s in project.get("sheets", []):
        yield f"name in sheet '{s.get('name')}'", s.get("named_expressions") or []


def _local_names(project: Dict[str, Any]) -> Dict[str, set]:
    """Case-folded sheet name -> case-folded names of its sheet-local named
    ranges, so that references like Data.Rates are recognised."""
    result: Dict[str, set] = {}
    for s in project.get("sheets", []):
        names = {str(item.get("name")).casefold()
                 for item in s.get("named_expressions") or []
                 if isinstance(item, dict) and item.get("name")}
        if names:
            result[str(s.get("name", "")).casefold()] = names
    return result


def _sheet_reference_sites(project: Dict[str, Any], name: str,
                           skip_sheet: Optional[int] = None) -> List[str]:
    """List where formulas / named ranges refer to sheet ``name``."""
    key = name.casefold()
    local = _local_names(project)
    sites: List[str] = []
    for i, s in enumerate(project.get("sheets", [])):
        if i == skip_sheet:
            continue
        for ref, cell in (s.get("cells") or {}).items():
            formula = cell.get("formula")
            if formula and key in referenced_sheets(formula, local):
                sites.append(f"{s.get('name')}.{ref}")
        for item in s.get("named_expressions") or []:
            if any(key in referenced_sheets(str(item.get(a) or ""), local)
                   for a in NAMED_EXPRESSION_REF_ATTRS):
                sites.append(f"name '{item.get('name')}' in sheet '{s.get('name')}'")
    for item in project.get("named_expressions") or []:
        if any(key in referenced_sheets(str(item.get(a) or ""), local)
               for a in NAMED_EXPRESSION_REF_ATTRS):
            sites.append(f"name '{item.get('name')}'")
    return sites


def _ensure_calc(project: Dict[str, Any]) -> None:
    """Ensure the project is a Calc document."""
    if project.get("type") != "calc":
        raise ValueError(
            f"Document type is '{project.get('type')}', expected 'calc'."
        )
    if "sheets" not in project:
        project["sheets"] = []


def _get_sheet(project: Dict[str, Any], sheet: int) -> Dict[str, Any]:
    """Get a sheet by index."""
    sheets = project.get("sheets", [])
    if sheet < 0 or sheet >= len(sheets):
        raise IndexError(
            f"Sheet index {sheet} out of range (0-{len(sheets) - 1})"
        )
    return sheets[sheet]


def _validate_cell_ref(ref: str) -> str:
    """Validate and normalize a cell reference like 'A1', 'B12'."""
    ref = ref.upper().strip()
    col = ""
    row = ""
    for ch in ref:
        if ch.isalpha():
            if row:
                raise ValueError(f"Invalid cell reference: {ref}")
            col += ch
        elif ch.isdigit():
            row += ch
        else:
            raise ValueError(f"Invalid cell reference: {ref}")
    if not col or not row:
        raise ValueError(f"Invalid cell reference: {ref}")
    row_num = int(row)
    if row_num < 1:
        raise ValueError(f"Row number must be >= 1, got {row_num}")
    return col + row


def add_sheet(
    project: Dict[str, Any],
    name: str = "Sheet",
    position: Optional[int] = None,
) -> Dict[str, Any]:
    """Add a new sheet to the spreadsheet."""
    _ensure_calc(project)
    sheets = project["sheets"]

    # Check for duplicate names (case-insensitive, as in LibreOffice)
    existing = {s["name"].casefold() for s in sheets}
    if name.casefold() in existing:
        raise ValueError(f"Sheet name '{name}' already exists.")

    sheet = {"name": name, "cells": {}}

    if position is not None:
        if position < 0 or position > len(sheets):
            raise IndexError(
                f"Position {position} out of range (0-{len(sheets)})"
            )
        sheets.insert(position, sheet)
    else:
        sheets.append(sheet)

    return sheet


def remove_sheet(
    project: Dict[str, Any],
    sheet: int,
    force: bool = False,
) -> Dict[str, Any]:
    """Remove a sheet by index.

    Refuses when formulas or named ranges elsewhere still refer to the sheet
    (they would evaluate to #REF! / #NAME?), unless ``force`` is set.
    """
    _ensure_calc(project)
    sheets = project["sheets"]
    if not sheets:
        raise ValueError("No sheets to remove.")
    if len(sheets) <= 1:
        raise ValueError("Cannot remove the last sheet.")
    if sheet < 0 or sheet >= len(sheets):
        raise IndexError(
            f"Sheet index {sheet} out of range (0-{len(sheets) - 1})"
        )
    if not force:
        name = sheets[sheet].get("name", "")
        sites = _sheet_reference_sites(project, name, skip_sheet=sheet)
        if sites:
            shown = ", ".join(sites[:8]) + (" ..." if len(sites) > 8 else "")
            raise ValueError(
                f"Sheet '{name}' is still referenced by {len(sites)} "
                f"formula(s)/name(s): {shown}. Update them first, or use "
                f"--force to remove the sheet anyway (they will show errors)."
            )
    return sheets.pop(sheet)


def rename_sheet(
    project: Dict[str, Any],
    sheet: int,
    name: str,
) -> Dict[str, Any]:
    """Rename a sheet and update every formula / named range that refers to it."""
    _ensure_calc(project)
    s = _get_sheet(project, sheet)
    # Check for duplicate names (case-insensitive, as in LibreOffice; the
    # reference rewriting below matches names the same way)
    existing = {
        sh["name"].casefold()
        for i, sh in enumerate(project["sheets"]) if i != sheet
    }
    if name.casefold() in existing:
        raise ValueError(f"Sheet name '{name}' already exists.")
    old = s.get("name", "")
    if old and old != name:
        local = _local_names(project)
        for sh in project["sheets"]:
            for cell in (sh.get("cells") or {}).values():
                if cell.get("formula"):
                    cell["formula"] = rename_sheet_refs(
                        cell["formula"], old, name, local)
        for _, items in _named_expression_lists(project):
            for item in items:
                for attr in NAMED_EXPRESSION_REF_ATTRS:
                    if item.get(attr):
                        item[attr] = rename_sheet_refs(
                            str(item[attr]), old, name, local)
    s["name"] = name
    return s


def set_cell(
    project: Dict[str, Any],
    ref: str,
    value: Any,
    cell_type: str = "string",
    sheet: int = 0,
    formula: Optional[str] = None,
) -> Dict[str, Any]:
    """Set a cell value."""
    _ensure_calc(project)
    ref = _validate_cell_ref(ref)
    s = _get_sheet(project, sheet)

    if "cells" not in s:
        s["cells"] = {}

    cell_data = {"value": value, "type": cell_type}
    if formula:
        cell_data["formula"] = normalize_formula(formula)
    if cell_type == "float" and not (formula and value in ("", None)):
        try:
            cell_data["value"] = float(value)
        except (ValueError, TypeError):
            raise ValueError(f"Cannot convert '{value}' to float")

    s["cells"][ref] = cell_data
    return {"ref": ref, "sheet": sheet, **cell_data}


def get_cell(
    project: Dict[str, Any],
    ref: str,
    sheet: int = 0,
) -> Dict[str, Any]:
    """Get a cell value."""
    _ensure_calc(project)
    ref = _validate_cell_ref(ref)
    s = _get_sheet(project, sheet)
    cells = s.get("cells", {})
    if ref not in cells:
        return {"ref": ref, "sheet": sheet, "value": None, "type": "empty"}
    cell = cells[ref]
    return {"ref": ref, "sheet": sheet, **cell}


def clear_cell(
    project: Dict[str, Any],
    ref: str,
    sheet: int = 0,
) -> Dict[str, Any]:
    """Clear a cell."""
    _ensure_calc(project)
    ref = _validate_cell_ref(ref)
    s = _get_sheet(project, sheet)
    cells = s.get("cells", {})
    if ref in cells:
        removed = cells.pop(ref)
        return {"ref": ref, "sheet": sheet, "cleared": True, **removed}
    return {"ref": ref, "sheet": sheet, "cleared": False}


def list_sheets(project: Dict[str, Any]) -> List[Dict[str, Any]]:
    """List all sheets with their indices and cell counts."""
    _ensure_calc(project)
    result = []
    for i, sheet in enumerate(project.get("sheets", [])):
        result.append({
            "index": i,
            "name": sheet.get("name", f"Sheet{i+1}"),
            "cell_count": len(sheet.get("cells", {})),
        })
    return result


def get_sheet_data(
    project: Dict[str, Any],
    sheet: int = 0,
) -> Dict[str, Any]:
    """Get all data in a sheet."""
    _ensure_calc(project)
    s = _get_sheet(project, sheet)
    return {
        "name": s.get("name", "Sheet"),
        "cells": s.get("cells", {}),
        "cell_count": len(s.get("cells", {})),
    }
