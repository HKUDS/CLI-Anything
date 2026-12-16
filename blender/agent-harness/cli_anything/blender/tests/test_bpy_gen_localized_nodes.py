"""Generated scripts must find shader nodes when Blender translates node names.

With a non-English UI and "Translate New Data" enabled, new nodes are named in
that language (e.g. 'Generico BSDF' instead of 'Principled BSDF'), so looking
them up by display name silently skips material and world settings (#850).
"""

import sys
import types
from typing import Any, Dict, List

from cli_anything.blender.utils.bpy_gen import generate_full_script

from .test_bpy_gen import _minimal_project


class _Socket:
    def __init__(self) -> None:
        self.default_value = None


class _Inputs(dict):
    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class _Node:
    def __init__(self, name: str, bl_idname: str, sockets: List[str]) -> None:
        self.name = name
        self.bl_idname = bl_idname
        self.inputs = _Inputs((s, _Socket()) for s in sockets)


class _Nodes(list):
    def get(self, name: str):
        return next((n for n in self if n.name == name), None)

    def new(self, bl_idname: str):
        node = _Node(bl_idname, bl_idname, ["Color", "Strength"])
        self.append(node)
        return node


class _Tree:
    def __init__(self, nodes: _Nodes) -> None:
        self.nodes = nodes
        self.links = self

    def new(self, *_args):
        return None


class _ID:
    def __init__(self, name: str, tree: _Tree) -> None:
        self.name = name
        self.node_tree = tree
        self.use_nodes = True


class _Materials(dict):
    bsdf_name = "Principled BSDF"

    def new(self, name: str):
        tree = _Tree(_Nodes([
            _Node(self.bsdf_name, "ShaderNodeBsdfPrincipled",
                  ["Base Color", "Metallic", "Roughness", "Specular IOR Level",
                   "Alpha", "Emission Color", "Emission Strength"]),
            _Node("Material Output", "ShaderNodeOutputMaterial", ["Surface"]),
        ]))
        mat = _ID(name, tree)
        self[name] = mat
        return mat


class _Worlds(dict):
    def get(self, name, default=None):
        return super().get(name, default)

    def new(self, name: str):
        world = _ID(name, _Tree(_Nodes()))
        self[name] = world
        return world


def _run_generated(language_nodes: Dict[str, str]) -> Dict[str, Any]:
    project = _minimal_project()
    project["world"]["background_color"] = [0.9, 0.1, 0.1]
    project["materials"] = [{
        "name": "Red",
        "color": [0.8, 0.05, 0.04, 1.0],
        "metallic": 0.3,
        "roughness": 0.2,
        "emission_color": [0.1, 0.2, 0.3, 1.0],
        "emission_strength": 2.0,
    }]
    script = generate_full_script(project, "/tmp/out.png")

    materials = _Materials()
    materials.bsdf_name = language_nodes["bsdf"]
    worlds = _Worlds()
    worlds["World"] = _ID("World", _Tree(_Nodes([
        _Node("World Output", "ShaderNodeOutputWorld", ["Surface"]),
        _Node(language_nodes["bg"], "ShaderNodeBackground", ["Color", "Strength"]),
    ])))

    class _Any:
        def __getattr__(self, _name):
            return _Any()

        def __call__(self, *a, **k):
            return None

        def __setattr__(self, name, value):
            object.__setattr__(self, name, value)

    class _Scene(_Any):
        pass

    scene = _Scene()
    scene.world = worlds["World"]

    class _Data(_Any):
        pass

    data = _Data()
    data.materials = materials
    data.worlds = worlds
    data.objects = {}

    bpy = types.ModuleType("bpy")
    bpy.data = data
    bpy.context = types.SimpleNamespace(scene=scene)
    bpy.ops = _Any()

    saved = sys.modules.get("bpy")
    sys.modules["bpy"] = bpy
    try:
        exec(compile(script, "<generated>", "exec"), {"__name__": "__main__"})
    finally:
        if saved is None:
            sys.modules.pop("bpy", None)
        else:
            sys.modules["bpy"] = saved
    return {"material": materials["Red"], "world": worlds["World"]}


def _bsdf(mat):
    return next(n for n in mat.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")


def _bg(world):
    return next(n for n in world.node_tree.nodes if n.bl_idname == "ShaderNodeBackground")


def _check(names: Dict[str, str]) -> None:
    res = _run_generated(names)
    bsdf = _bsdf(res["material"])
    assert tuple(bsdf.inputs["Base Color"].default_value or ()) == (0.8, 0.05, 0.04, 1.0)
    assert bsdf.inputs["Metallic"].default_value == 0.3
    assert bsdf.inputs["Roughness"].default_value == 0.2
    assert bsdf.inputs["Emission Strength"].default_value == 2.0
    assert tuple(_bg(res["world"]).inputs[0].default_value or ()) == (0.9, 0.1, 0.1, 1.0)


def test_english_node_names_still_work() -> None:
    _check({"bsdf": "Principled BSDF", "bg": "Background"})


def test_translated_node_names_italian() -> None:
    _check({"bsdf": "Generico BSDF", "bg": "Sfondo"})


def test_translated_node_names_japanese() -> None:
    _check({"bsdf": "プリンシプルBSDF", "bg": "背景"})
