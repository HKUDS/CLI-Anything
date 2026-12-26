"""Workflow management — load, save, list, and validate ComfyUI workflow JSON files.

ComfyUI workflows are node graphs stored as JSON. Each node has a class_type
and an inputs dict. This module handles the file-level operations for workflows.
"""

import json
from graphlib import CycleError, TopologicalSorter
from pathlib import Path


def load_workflow(path: str) -> dict:
    """Load a ComfyUI workflow from a JSON file.

    Args:
        path: Path to the workflow JSON file.

    Returns:
        Workflow dict (node graph).

    Raises:
        RuntimeError: If the file does not exist or is not valid JSON.
    """
    p = Path(path)
    if not p.exists():
        raise RuntimeError(f"Workflow file not found: {path}")
    if not p.suffix.lower() == ".json":
        raise RuntimeError(f"Workflow file must be a .json file, got: {path}")
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Invalid JSON in workflow file {path}: {e}") from e

    if not isinstance(data, dict):
        raise RuntimeError(
            f"Workflow file must contain a JSON object (node graph), got: {type(data).__name__}"
        )

    return data


def save_workflow(workflow: dict, path: str) -> dict:
    """Save a ComfyUI workflow to a JSON file.

    Args:
        workflow: Workflow dict (node graph).
        path: Destination path for the JSON file.

    Returns:
        Dict with status and saved path.

    Raises:
        RuntimeError: If the workflow is not a dict or write fails.
    """
    if not isinstance(workflow, dict):
        raise RuntimeError(
            f"Workflow must be a dict, got: {type(workflow).__name__}"
        )

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)

    try:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(workflow, f, indent=2)
    except OSError as e:
        raise RuntimeError(f"Failed to write workflow to {path}: {e}") from e

    return {"status": "saved", "path": str(p.resolve()), "node_count": len(workflow)}


def list_workflows(directory: str) -> list[dict]:
    """List all workflow JSON files in a directory.

    Args:
        directory: Directory to search for workflow files.

    Returns:
        Filename, path, node count and offline validation result for each file.

    Raises:
        RuntimeError: If the directory does not exist.
    """
    d = Path(directory)
    if not d.exists():
        raise RuntimeError(f"Workflow directory not found: {directory}")
    if not d.is_dir():
        raise RuntimeError(f"Not a directory: {directory}")

    results = []
    for p in sorted(d.glob("*.json")):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError, RecursionError):
            node_count = 0
            valid = False
        else:
            report = validate_workflow(data)
            node_count = report["node_count"]
            valid = report["valid"]

        results.append({
            "filename": p.name,
            "path": str(p.resolve()),
            "node_count": node_count,
            "valid": valid,
        })

    return results


def validate_workflow(workflow: dict) -> dict:
    """Validate a workflow's structure.

    Check API-format nodes, links and dependencies without a running server.
    Node availability, input types and output counts require server schemas.

    Args:
        workflow: Workflow dict to validate.

    Returns:
        Dict with 'valid' bool, 'node_count', 'errors' list, and 'warnings' list.
    """
    errors = []
    warnings = []

    if not isinstance(workflow, dict):
        return {
            "valid": False,
            "node_count": 0,
            "errors": [f"Workflow must be a dict, got: {type(workflow).__name__}"],
            "warnings": [],
        }

    if len(workflow) == 0:
        warnings.append("Workflow is empty (no nodes)")

    graph = TopologicalSorter()
    for node_id, node in workflow.items():
        if not isinstance(node, dict):
            errors.append(f"Node '{node_id}': must be a dict, got {type(node).__name__}")
            continue

        if "class_type" not in node:
            errors.append(f"Node '{node_id}': missing 'class_type' field")
        elif not isinstance(node["class_type"], str) or not node["class_type"].strip():
            errors.append(f"Node '{node_id}': 'class_type' must be a non-empty string")

        if "inputs" not in node:
            warnings.append(f"Node '{node_id}': missing 'inputs' field")
            continue
        if not isinstance(node["inputs"], dict):
            errors.append(
                f"Node '{node_id}': 'inputs' must be a dict, "
                f"got {type(node['inputs']).__name__}"
            )
            continue

        # A direct list is a link. Literal lists are wrapped in {"__value__": ...}.
        for name, value in node["inputs"].items():
            if not isinstance(value, list):
                continue
            where = f"Node '{node_id}', input '{name}'"
            if len(value) != 2 or not isinstance(value[0], str):
                errors.append(f"{where}: expected [node_id (string), output_index]")
                continue
            source, slot = value
            if type(slot) is not int or slot < 0:  # JSON booleans are not slots.
                errors.append(f"{where}: output index must be a non-negative integer")
            elif source not in workflow:
                errors.append(f"{where}: references missing node '{source}'")
            else:
                graph.add(node_id, source)

    try:
        graph.prepare()
    except CycleError as exc:
        errors.append("Dependency cycle: " + " -> ".join(exc.args[1]))

    return {
        "valid": len(errors) == 0,
        "node_count": len(workflow),
        "errors": errors,
        "warnings": warnings,
    }
