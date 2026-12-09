"""Declarative Ladder DSL -> OpenPLC Editor v4 `.ld` compiler & summarizer."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from typing import Any

# Layout constants matching OpenPLC Editor v4 legacy-style layout
RAIL_W = 3
RAIL_H = 40
CONTACT_W = 24
CONTACT_H = 24
COIL_W = 28
COIL_H = 24
PARALLEL_W = 4
PARALLEL_H = 2
BLOCK_W = 216
BLOCK_CONNECTOR_Y = 36
BLOCK_CONNECTOR_Y_OFFSET = 40
VAR_W = 80
VAR_H = 32
STEP_GAP_X = 90
BRANCH_GAP_Y = 90
START_X = 20
BASE_Y = 80

BLOCK_TEMPLATES: dict[str, dict[str, Any]] = {
    "TON": {
        "kind": "function-block",
        "executionControl": False,
        "wireInPin": "IN",
        "wireOutPin": "Q",
        "pins": [
            {"name": "IN", "class": "input", "type": "BOOL"},
            {"name": "PT", "class": "input", "type": "TIME"},
            {"name": "Q", "class": "output", "type": "BOOL"},
            {"name": "ET", "class": "output", "type": "TIME"},
        ],
    },
    "TOF": {
        "kind": "function-block",
        "executionControl": False,
        "wireInPin": "IN",
        "wireOutPin": "Q",
        "pins": [
            {"name": "IN", "class": "input", "type": "BOOL"},
            {"name": "PT", "class": "input", "type": "TIME"},
            {"name": "Q", "class": "output", "type": "BOOL"},
            {"name": "ET", "class": "output", "type": "TIME"},
        ],
    },
    "TP": {
        "kind": "function-block",
        "executionControl": False,
        "wireInPin": "IN",
        "wireOutPin": "Q",
        "pins": [
            {"name": "IN", "class": "input", "type": "BOOL"},
            {"name": "PT", "class": "input", "type": "TIME"},
            {"name": "Q", "class": "output", "type": "BOOL"},
            {"name": "ET", "class": "output", "type": "TIME"},
        ],
    },
    "CTU": {
        "kind": "function-block",
        "executionControl": False,
        "wireInPin": "CU",
        "wireOutPin": "Q",
        "pins": [
            {"name": "CU", "class": "input", "type": "BOOL"},
            {"name": "R", "class": "input", "type": "BOOL"},
            {"name": "PV", "class": "input", "type": "INT"},
            {"name": "Q", "class": "output", "type": "BOOL"},
            {"name": "CV", "class": "output", "type": "INT"},
        ],
    },
    "CTD": {
        "kind": "function-block",
        "executionControl": False,
        "wireInPin": "CD",
        "wireOutPin": "Q",
        "pins": [
            {"name": "CD", "class": "input", "type": "BOOL"},
            {"name": "LD", "class": "input", "type": "BOOL"},
            {"name": "PV", "class": "input", "type": "INT"},
            {"name": "Q", "class": "output", "type": "BOOL"},
            {"name": "CV", "class": "output", "type": "INT"},
        ],
    },
    "CTUD": {
        "kind": "function-block",
        "executionControl": False,
        "wireInPin": "CU",
        "wireOutPin": "QU",
        "pins": [
            {"name": "CU", "class": "input", "type": "BOOL"},
            {"name": "CD", "class": "input", "type": "BOOL"},
            {"name": "R", "class": "input", "type": "BOOL"},
            {"name": "LD", "class": "input", "type": "BOOL"},
            {"name": "PV", "class": "input", "type": "INT"},
            {"name": "QU", "class": "output", "type": "BOOL"},
            {"name": "QD", "class": "output", "type": "BOOL"},
            {"name": "CV", "class": "output", "type": "INT"},
        ],
    },
    "R_TRIG": {
        "kind": "function-block",
        "executionControl": False,
        "wireInPin": "CLK",
        "wireOutPin": "Q",
        "pins": [
            {"name": "CLK", "class": "input", "type": "BOOL"},
            {"name": "Q", "class": "output", "type": "BOOL"},
        ],
    },
    "F_TRIG": {
        "kind": "function-block",
        "executionControl": False,
        "wireInPin": "CLK",
        "wireOutPin": "Q",
        "pins": [
            {"name": "CLK", "class": "input", "type": "BOOL"},
            {"name": "Q", "class": "output", "type": "BOOL"},
        ],
    },
    "SR": {
        "kind": "function-block",
        "executionControl": False,
        "wireInPin": "S1",
        "wireOutPin": "Q1",
        "pins": [
            {"name": "S1", "class": "input", "type": "BOOL"},
            {"name": "R", "class": "input", "type": "BOOL"},
            {"name": "Q1", "class": "output", "type": "BOOL"},
        ],
    },
    "RS": {
        "kind": "function-block",
        "executionControl": False,
        "wireInPin": "S",
        "wireOutPin": "Q1",
        "pins": [
            {"name": "S", "class": "input", "type": "BOOL"},
            {"name": "R1", "class": "input", "type": "BOOL"},
            {"name": "Q1", "class": "output", "type": "BOOL"},
        ],
    },
    "MOVE": {
        "kind": "function",
        "executionControl": True,
        "wireInPin": "EN",
        "wireOutPin": "ENO",
        "pins": [
            {"name": "EN", "class": "input", "type": "BOOL"},
            {"name": "IN", "class": "input", "type": "ANY"},
            {"name": "ENO", "class": "output", "type": "BOOL"},
            {"name": "OUT", "class": "output", "type": "ANY"},
        ],
    },
}

for _fn in ("ADD", "SUB", "MUL", "DIV", "MOD"):
    BLOCK_TEMPLATES[_fn] = {
        "kind": "function",
        "executionControl": True,
        "wireInPin": "EN",
        "wireOutPin": "ENO",
        "pins": [
            {"name": "EN", "class": "input", "type": "BOOL"},
            {"name": "IN1", "class": "input", "type": "ANY_NUM"},
            {"name": "IN2", "class": "input", "type": "ANY_NUM"},
            {"name": "ENO", "class": "output", "type": "BOOL"},
            {"name": "OUT", "class": "output", "type": "ANY_NUM"},
        ],
    }

for _cmp in ("EQ", "NE", "GT", "GE", "LT", "LE"):
    BLOCK_TEMPLATES[_cmp] = {
        "kind": "function",
        "executionControl": True,
        "wireInPin": "EN",
        "wireOutPin": "ENO",
        "pins": [
            {"name": "EN", "class": "input", "type": "BOOL"},
            {"name": "IN1", "class": "input", "type": "ANY_ELEMENTARY"},
            {"name": "IN2", "class": "input", "type": "ANY_ELEMENTARY"},
            {"name": "ENO", "class": "output", "type": "BOOL"},
            {"name": "OUT", "class": "output", "type": "BOOL"},
        ],
    }


@dataclass
class _Seq:
    value: int = 1000

    def next(self) -> str:
        val = str(self.value)
        self.value += 1
        return val


def _mk_handle(
    handle_id: str,
    position: str,
    handle_type: str,
    glb_x: float,
    glb_y: float,
    rel_x: float,
    rel_y: float,
) -> dict[str, Any]:
    return {
        "id": handle_id,
        "position": position,
        "type": handle_type,
        "isConnectable": False,
        "glbPosition": {"x": glb_x, "y": glb_y},
        "relPosition": {"x": rel_x, "y": rel_y},
    }


def _create_power_rail(node_id: str, x: float, y: float, side: str, seq: _Seq) -> dict[str, Any]:
    is_left = side == "left"
    handle = _mk_handle(
        "left-rail" if is_left else "right-rail",
        "right" if is_left else "left",
        "source" if is_left else "target",
        x + RAIL_W,
        y + RAIL_H / 2,
        RAIL_W,
        RAIL_H / 2,
    )
    data: dict[str, Any] = {
        "handles": [handle],
        "inputHandles": [] if is_left else [handle],
        "outputHandles": [handle] if is_left else [],
        "numericId": seq.next(),
        "variant": side,
        "variable": {"name": ""},
        "executionOrder": 0,
        "draggable": False,
        "selectable": False,
        "deletable": False,
    }
    if is_left:
        data["outputConnector"] = handle
    else:
        data["inputConnector"] = handle

    return {
        "id": node_id,
        "type": "powerRail",
        "position": {"x": x, "y": y},
        "width": RAIL_W,
        "height": RAIL_H,
        "measured": {"width": RAIL_W, "height": RAIL_H},
        "draggable": False,
        "selectable": False,
        "data": data,
    }


def _create_io_node(
    node_id: str,
    node_type: str,
    x: float,
    y: float,
    width: float,
    height: float,
    var_name: str,
    variant: str,
    seq: _Seq,
) -> dict[str, Any]:
    in_h = _mk_handle("input", "left", "target", x, y + height / 2, 0, height / 2)
    out_h = _mk_handle("output", "right", "source", x + width, y + height / 2, width, height / 2)
    return {
        "id": node_id,
        "type": node_type,
        "position": {"x": x, "y": y},
        "width": width,
        "height": height,
        "measured": {"width": width, "height": height},
        "draggable": True,
        "selectable": True,
        "data": {
            "handles": [in_h, out_h],
            "inputHandles": [in_h],
            "outputHandles": [out_h],
            "inputConnector": in_h,
            "outputConnector": out_h,
            "numericId": seq.next(),
            "variant": variant,
            "variable": {"name": var_name},
            "executionOrder": 0,
            "draggable": True,
            "selectable": True,
            "deletable": True,
        },
    }


def _create_parallel(node_id: str, x: float, y: float, kind: str, seq: _Seq) -> dict[str, Any]:
    in_left = _mk_handle("input", "left", "target", x, y + PARALLEL_H / 2, 0, PARALLEL_H / 2)
    out_right = _mk_handle("output-right", "right", "source", x + PARALLEL_W, y + PARALLEL_H / 2, PARALLEL_W, PARALLEL_H / 2)
    down = _mk_handle(
        "output-down" if kind == "open" else "input-down",
        "bottom",
        "source" if kind == "open" else "target",
        x + PARALLEL_W / 2,
        y + PARALLEL_H,
        PARALLEL_W / 2,
        PARALLEL_H,
    )
    top = _mk_handle(
        "output-top" if kind == "close" else "input-top",
        "top",
        "source" if kind == "close" else "target",
        x + PARALLEL_W / 2,
        y,
        PARALLEL_W / 2,
        0,
    )
    return {
        "id": node_id,
        "type": "parallel",
        "position": {"x": x, "y": y},
        "width": PARALLEL_W,
        "height": PARALLEL_H,
        "measured": {"width": PARALLEL_W, "height": PARALLEL_H},
        "draggable": False,
        "selectable": False,
        "data": {
            "handles": [in_left, out_right, down, top],
            "inputHandles": [in_left, top] if kind == "open" else [in_left, down],
            "outputHandles": [out_right, down] if kind == "open" else [out_right, top],
            "inputConnector": in_left,
            "outputConnector": out_right,
            "parallelInputConnector": down if kind == "close" else top,
            "parallelOutputConnector": down if kind == "open" else top,
            "numericId": seq.next(),
            "type": kind,
            "variable": {"name": ""},
            "executionOrder": 0,
            "draggable": False,
            "selectable": False,
            "deletable": False,
        },
    }


def _create_variable_node(
    node_id: str,
    x: float,
    y: float,
    variant: str,
    expr: str,
    block_id: str,
    handle_id: str,
    var_type: str,
    seq: _Seq,
) -> dict[str, Any]:
    h = _mk_handle(
        variant,
        "right" if variant == "input" else "left",
        "source" if variant == "input" else "target",
        x + VAR_W if variant == "input" else x,
        y + VAR_H / 2,
        VAR_W if variant == "input" else 0,
        VAR_H / 2,
    )
    data: dict[str, Any] = {
        "handles": [h],
        "inputHandles": [h] if variant == "output" else [],
        "outputHandles": [h] if variant == "input" else [],
        "numericId": seq.next(),
        "variant": variant,
        "variable": {"name": expr},
        "executionOrder": 0,
        "draggable": False,
        "selectable": True,
        "deletable": True,
        "block": {
            "id": block_id,
            "handleId": handle_id,
            "variableType": {"type": {"definition": "base-type", "value": var_type}},
        },
    }
    if variant == "output":
        data["inputConnector"] = h
    else:
        data["outputConnector"] = h

    return {
        "id": node_id,
        "type": "variable",
        "position": {"x": x, "y": y},
        "width": VAR_W,
        "height": VAR_H,
        "measured": {"width": VAR_W, "height": VAR_H},
        "draggable": False,
        "selectable": True,
        "data": data,
    }


def _resolve_block_template(step: dict[str, Any]) -> dict[str, Any]:
    key = str(step["type"]).upper()
    base = BLOCK_TEMPLATES.get(key)
    if base:
        exec_ctrl = step.get("executionControl")
        if exec_ctrl is None or exec_ctrl == base["executionControl"]:
            return {
                **base,
                "wireInPin": step.get("wireInPin") or base["wireInPin"],
                "wireOutPin": step.get("wireOutPin") or base["wireOutPin"],
            }
        others = [p for p in base["pins"] if p["name"] not in ("EN", "ENO")]
        pins = (
            [{"name": "EN", "class": "input", "type": "BOOL"}, {"name": "ENO", "class": "output", "type": "BOOL"}, *others]
            if exec_ctrl
            else others
        )
        default_in = "EN" if exec_ctrl else next((p["name"] for p in others if p["class"] == "input"), "IN")
        default_out = "ENO" if exec_ctrl else next((p["name"] for p in others if p["class"] == "output"), "OUT")
        return {
            "kind": base["kind"],
            "executionControl": exec_ctrl,
            "wireInPin": step.get("wireInPin") or default_in,
            "wireOutPin": step.get("wireOutPin") or default_out,
            "pins": pins,
        }

    use_exec = step.get("executionControl")
    if use_exec is None:
        use_exec = not bool(step.get("instance"))
    pins: list[dict[str, str]] = []
    if use_exec:
        pins.append({"name": "EN", "class": "input", "type": "BOOL"})
    for in_pin in (step.get("inputs") or {}).keys():
        if in_pin != "EN":
            pins.append({"name": in_pin, "class": "input", "type": "ANY"})
    if use_exec:
        pins.append({"name": "ENO", "class": "output", "type": "BOOL"})
    for out_pin in (step.get("outputs") or {}).keys():
        if out_pin != "ENO":
            pins.append({"name": out_pin, "class": "output", "type": "ANY"})
    wire_in = step.get("wireInPin") or ("EN" if use_exec else next((p["name"] for p in pins if p["class"] == "input"), "IN"))
    wire_out = step.get("wireOutPin") or ("ENO" if use_exec else next((p["name"] for p in pins if p["class"] == "output"), "OUT"))
    return {
        "kind": "function-block" if step.get("instance") else "function",
        "executionControl": use_exec,
        "wireInPin": wire_in,
        "wireOutPin": wire_out,
        "pins": pins,
    }


def _short_id() -> str:
    return uuid.uuid4().hex[:8]


def _build_steps_layout(
    steps: list[dict[str, Any]],
    start_x: float,
    center_y: float,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    incoming: list[tuple[str, str]],
    seq: _Seq,
) -> tuple[list[tuple[str, str]], float, float]:
    cursor_x = start_x
    prev_exits = incoming
    max_x = start_x
    max_y = center_y + 60

    def link(src: tuple[str, str], dst: tuple[str, str]) -> None:
        edges.append(
            {
                "id": f"e_{src[0]}_{src[1]}_{dst[0]}_{dst[1]}_{_short_id()[:6]}",
                "source": src[0],
                "sourceHandle": src[1],
                "target": dst[0],
                "targetHandle": dst[1],
                "type": "smoothstep",
            }
        )

    for step in steps:
        kind = step.get("kind")
        if kind == "contact":
            node_id = f"contact_{_short_id()}"
            nodes.append(
                _create_io_node(
                    node_id,
                    "contact",
                    cursor_x,
                    center_y - CONTACT_H / 2,
                    CONTACT_W,
                    CONTACT_H,
                    step["var"],
                    step.get("variant", "default"),
                    seq,
                )
            )
            for p in prev_exits:
                link(p, (node_id, "input"))
            prev_exits = [(node_id, "output")]
            cursor_x += CONTACT_W + STEP_GAP_X
            max_x = max(max_x, cursor_x)

        elif kind == "coil":
            node_id = f"coil_{_short_id()}"
            nodes.append(
                _create_io_node(
                    node_id,
                    "coil",
                    cursor_x,
                    center_y - COIL_H / 2,
                    COIL_W,
                    COIL_H,
                    step["var"],
                    step.get("variant", "default"),
                    seq,
                )
            )
            for p in prev_exits:
                link(p, (node_id, "input"))
            prev_exits = [(node_id, "output")]
            cursor_x += COIL_W + STEP_GAP_X
            max_x = max(max_x, cursor_x)

        elif kind == "block":
            tpl = _resolve_block_template(step)
            in_pins = [p for p in tpl["pins"] if p["class"] == "input"]
            out_pins = [p for p in tpl["pins"] if p["class"] == "output"]
            rows = max(len(in_pins), len(out_pins), 1)
            block_h = max(128, BLOCK_CONNECTOR_Y + (rows - 1) * BLOCK_CONNECTOR_Y_OFFSET + 32)
            block_id = f"block_{_short_id()}"
            inputs_map = step.get("inputs") or {}
            outputs_map = step.get("outputs") or {}
            block_x = cursor_x + (VAR_W + 40 if inputs_map else 0)
            block_y = center_y - BLOCK_CONNECTOR_Y

            left_h = [
                _mk_handle(
                    p["name"],
                    "left",
                    "target",
                    block_x,
                    block_y + BLOCK_CONNECTOR_Y + idx * BLOCK_CONNECTOR_Y_OFFSET,
                    0,
                    BLOCK_CONNECTOR_Y + idx * BLOCK_CONNECTOR_Y_OFFSET,
                )
                for idx, p in enumerate(in_pins)
            ]
            right_h = [
                _mk_handle(
                    p["name"],
                    "right",
                    "source",
                    block_x + BLOCK_W,
                    block_y + BLOCK_CONNECTOR_Y + idx * BLOCK_CONNECTOR_Y_OFFSET,
                    BLOCK_W,
                    BLOCK_CONNECTOR_Y + idx * BLOCK_CONNECTOR_Y_OFFSET,
                )
                for idx, p in enumerate(out_pins)
            ]
            connected_vars: list[dict[str, Any]] = []
            block_node = {
                "id": block_id,
                "type": "block",
                "position": {"x": block_x, "y": block_y},
                "width": BLOCK_W,
                "height": block_h,
                "measured": {"width": BLOCK_W, "height": block_h},
                "draggable": True,
                "selectable": True,
                "data": {
                    "handles": [*left_h, *right_h],
                    "inputHandles": left_h,
                    "outputHandles": right_h,
                    "inputConnector": left_h[0] if left_h else None,
                    "outputConnector": right_h[0] if right_h else None,
                    "numericId": seq.next(),
                    "variant": {
                        "name": str(step["type"]).upper(),
                        "type": tpl["kind"],
                        "variables": [
                            {
                                "name": p["name"],
                                "class": p["class"],
                                "type": {
                                    "definition": "generic-type" if str(p["type"]).startswith("ANY") else "base-type",
                                    "value": p["type"],
                                },
                            }
                            for p in tpl["pins"]
                        ],
                        "documentation": "",
                        "extensible": False,
                    },
                    "variable": {"name": step.get("instance") or ""},
                    "executionOrder": 0,
                    "executionControl": tpl["executionControl"],
                    "lockExecutionControl": tpl["kind"] == "function",
                    "connectedVariables": connected_vars,
                    "draggable": True,
                    "selectable": True,
                    "deletable": True,
                },
            }
            nodes.append(block_node)

            for p in prev_exits:
                link(p, (block_id, tpl["wireInPin"]))

            for pin_name, expr in inputs_map.items():
                idx = next((i for i, p in enumerate(in_pins) if p["name"] == pin_name), -1)
                if idx == -1:
                    continue
                pin_y = block_y + BLOCK_CONNECTOR_Y + idx * BLOCK_CONNECTOR_Y_OFFSET
                var_id = f"var_{_short_id()}"
                nodes.append(
                    _create_variable_node(
                        var_id,
                        block_x - VAR_W - 24,
                        pin_y - VAR_H / 2,
                        "input",
                        str(expr),
                        block_id,
                        pin_name,
                        in_pins[idx]["type"],
                        seq,
                    )
                )
                link((var_id, "input"), (block_id, pin_name))
                connected_vars.append({"handleId": pin_name, "type": "input", "variable": {"name": str(expr)}})

            has_out_vars = False
            for pin_name, var_name in outputs_map.items():
                idx = next((i for i, p in enumerate(out_pins) if p["name"] == pin_name), -1)
                if idx == -1:
                    continue
                has_out_vars = True
                pin_y = block_y + BLOCK_CONNECTOR_Y + idx * BLOCK_CONNECTOR_Y_OFFSET
                var_id = f"var_{_short_id()}"
                nodes.append(
                    _create_variable_node(
                        var_id,
                        block_x + BLOCK_W + 24,
                        pin_y - VAR_H / 2,
                        "output",
                        str(var_name),
                        block_id,
                        pin_name,
                        out_pins[idx]["type"],
                        seq,
                    )
                )
                link((block_id, pin_name), (var_id, "output"))
                connected_vars.append({"handleId": pin_name, "type": "output", "variable": {"name": str(var_name)}})

            prev_exits = [(block_id, tpl["wireOutPin"])]
            cursor_x = block_x + BLOCK_W + (VAR_W + 60 if has_out_vars else STEP_GAP_X)
            max_x = max(max_x, cursor_x)
            max_y = max(max_y, block_y + block_h + 40)

        elif kind == "parallel":
            branches = step.get("branches") or []
            if len(branches) < 2:
                raise ValueError("Parallel block must contain at least 2 branches.")
            open_id = f"p_open_{_short_id()}"
            nodes.append(_create_parallel(open_id, cursor_x, center_y - PARALLEL_H / 2, "open", seq))
            for p in prev_exits:
                link(p, (open_id, "input"))

            branch_start_x = cursor_x + 50
            branch_max_x = branch_start_x
            branch_y = center_y
            branch_exits: list[tuple[str, str]] = []
            for b_idx, branch in enumerate(branches):
                if not branch:
                    raise ValueError(f"Parallel branch {b_idx} cannot be empty.")
                src_handle = "output-right" if b_idx == 0 else "output-down"
                exits, b_max_x, b_max_y = _build_steps_layout(
                    branch,
                    branch_start_x,
                    branch_y,
                    nodes,
                    edges,
                    [(open_id, src_handle)],
                    seq,
                )
                branch_max_x = max(branch_max_x, b_max_x)
                max_y = max(max_y, b_max_y)
                branch_exits.extend(exits)
                branch_y = max(branch_y + BRANCH_GAP_Y, b_max_y + 20)

            close_id = f"p_close_{_short_id()}"
            nodes.append(_create_parallel(close_id, branch_max_x + 20, center_y - PARALLEL_H / 2, "close", seq))
            for idx, ex in enumerate(branch_exits):
                link(ex, (close_id, "input" if idx == 0 else "input-down"))

            prev_exits = [(close_id, "output-right")]
            cursor_x = branch_max_x + 20 + PARALLEL_W + STEP_GAP_X
            max_x = max(max_x, cursor_x)
        else:
            raise ValueError(f'Unsupported ladder step kind: "{kind}"')

    return prev_exits, max_x, max_y


def _build_rung(index: int, rung_dsl: dict[str, Any], seq: _Seq) -> dict[str, Any]:
    flow = rung_dsl.get("flow") or []
    if not flow:
        raise ValueError(f"Rung {index} has empty flow.")

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    left_id = f"left_rail_{index}_{_short_id()[:6]}"
    nodes.append(_create_power_rail(left_id, START_X, BASE_Y - RAIL_H / 2, "left", seq))

    exits, max_x, max_y = _build_steps_layout(
        flow,
        START_X + RAIL_W + STEP_GAP_X,
        BASE_Y,
        nodes,
        edges,
        [(left_id, "left-rail")],
        seq,
    )

    right_x = max(max_x + 40, 1280)
    right_id = f"right_rail_{index}_{_short_id()[:6]}"
    nodes.append(_create_power_rail(right_id, right_x, BASE_Y - RAIL_H / 2, "right", seq))
    for ex in exits:
        edges.append(
            {
                "id": f"e_{ex[0]}_{ex[1]}_{right_id}_right-rail_{_short_id()[:6]}",
                "source": ex[0],
                "sourceHandle": ex[1],
                "target": right_id,
                "targetHandle": "right-rail",
                "type": "smoothstep",
            }
        )

    bounds_w = max(1400, int(right_x + 120))
    bounds_h = max(200, int(max_y + 40))
    return {
        "id": f"rung_{index}_{_short_id()[:6]}",
        "comment": rung_dsl.get("comment", ""),
        "defaultBounds": [bounds_w, bounds_h],
        "reactFlowViewport": [bounds_w, bounds_h],
        "selectedNodes": [],
        "nodes": nodes,
        "edges": edges,
    }


def _render_var_section(keyword: str, variables: list[dict[str, Any]]) -> str:
    if not variables:
        return ""
    lines = [f"  {keyword}"]
    for v in variables:
        init = f" := {v['initialValue']}" if v.get("initialValue") is not None else ""
        lines.append(f"    {v['name']} : {v['type']}{init};")
    lines.append("  END_VAR")
    return "\n".join(lines)


def build_ladder_pou_file(spec: dict[str, Any]) -> str:
    """Compile a declarative Ladder POU spec into an OpenPLC Editor v4 `.ld` file."""
    name = str(spec["name"]).strip()
    if not re.match(r"^[A-Za-z_]\w*$", name):
        raise ValueError(f'Invalid POU name "{name}".')

    kind = spec.get("kind", "program")
    header_kw = "FUNCTION_BLOCK" if kind == "function-block" else "PROGRAM"
    end_kw = "END_FUNCTION_BLOCK" if kind == "function-block" else "END_PROGRAM"

    variables = spec.get("variables") or []
    grouped = {
        "VAR_INPUT": [v for v in variables if v.get("class") == "input"],
        "VAR_OUTPUT": [v for v in variables if v.get("class") == "output"],
        "VAR_IN_OUT": [v for v in variables if v.get("class") == "inOut"],
        "VAR_EXTERNAL": [v for v in variables if v.get("class") == "external"],
        "VAR": [v for v in variables if v.get("class", "local") == "local"],
    }

    var_blocks = [block for kw, items in grouped.items() if (block := _render_var_section(kw, items))]
    if not var_blocks:
        var_blocks = ["  VAR\n  END_VAR"]

    seq = _Seq()
    rungs = [_build_rung(idx, rung, seq) for idx, rung in enumerate(spec.get("rungs") or [])]
    body_json = json.dumps({"name": name, "rungs": rungs}, indent=2)
    return f"{header_kw} {name}\n" + "\n".join(var_blocks) + f"\n\n{body_json}\n{end_kw}\n"


def summarize_ladder_pou_file(content: str) -> dict[str, Any]:
    """Extract compact rung summary from an OpenPLC v4 `.ld` file."""
    start_idx = content.find("{")
    end_idx = content.rfind("}")
    if start_idx == -1 or end_idx == -1:
        raise RuntimeError("Invalid .ld file: JSON ladder body not found.")

    parsed = json.loads(content[start_idx : end_idx + 1])
    header = content[:start_idx].strip()
    rungs = []
    for idx, rung in enumerate(parsed.get("rungs", [])):
        nodes = rung.get("nodes", [])
        contacts = [
            f"{n['data']['variable']['name']}({n['data'].get('variant', 'default')})"
            for n in nodes
            if n.get("type") == "contact"
        ]
        coils = [
            f"{n['data']['variable']['name']}({n['data'].get('variant', 'default')})"
            for n in nodes
            if n.get("type") == "coil"
        ]
        blocks = [
            f"{n['data']['variant']['name']}({n['data']['variable'].get('name') or 'fn'})"
            for n in nodes
            if n.get("type") == "block"
        ]
        rungs.append(
            {
                "index": idx,
                "comment": rung.get("comment", ""),
                "contacts": contacts,
                "blocks": blocks,
                "coils": coils,
            }
        )

    return {
        "status": "ok",
        "name": parsed.get("name"),
        "header": header,
        "rungCount": len(rungs),
        "rungs": rungs,
    }
