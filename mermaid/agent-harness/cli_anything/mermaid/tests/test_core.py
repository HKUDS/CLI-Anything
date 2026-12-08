import json
import os
import tempfile

import pytest
from click.testing import CliRunner

from cli_anything.mermaid.core import export as export_mod
from cli_anything.mermaid.core import project as project_mod
from cli_anything.mermaid.core.session import Session, default_state
from cli_anything.mermaid.mermaid_cli import cli
from cli_anything.mermaid.utils import mermaid_backend


def test_default_state():
    state = default_state()
    assert "flowchart TD" in state["code"]
    assert json.loads(state["mermaid"])["theme"] == "default"


def test_save_open_roundtrip():
    session = Session()
    project_mod.new_project(session, sample="sequence")
    with tempfile.NamedTemporaryFile(suffix=".mermaid.json", delete=False) as fh:
        path = fh.name
    try:
        project_mod.save_project(session, path)
        other = Session()
        result = project_mod.open_project(other, path)
        assert result["line_count"] > 0
        assert "sequenceDiagram" in other.state["code"]
    finally:
        os.unlink(path)


def test_undo_redo():
    session = Session()
    session.new_project()
    original = session.state["code"]
    session.set_code("graph TD\n  A --> B\n")
    assert session.undo() is True
    assert session.state["code"] == original
    assert session.redo() is True
    assert "A --> B" in session.state["code"]


def test_backend_serialization_and_urls():
    serialized = mermaid_backend.serialize_state(default_state())
    assert serialized.startswith("pako:")
    assert mermaid_backend.build_render_url(serialized, "svg").startswith("https://")
    assert mermaid_backend.build_live_url(serialized, "view").startswith("https://")


def test_share_payload():
    session = Session()
    session.new_project()
    result = export_mod.share(session, mode="edit")
    assert result["mode"] == "edit"
    assert result["url"].startswith("https://mermaid.live/edit#")


@pytest.mark.parametrize("args", [
    ["diagram", "show"],
    ["diagram", "set", "--text", "graph TD"],
    ["export", "share"],
    ["export", "render", "out.svg"],
    ["project", "info"],
    ["project", "save"],
])
def test_no_project_open_is_clean_error(args):
    result = CliRunner().invoke(cli, args)
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert "Error: No project is open" in result.output

    result = CliRunner().invoke(cli, ["--json"] + args)
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert json.loads(result.output)["error"] == "No project is open"


@pytest.mark.parametrize("args", [
    ["project", "open", "/nope/missing.mmd"],
    ["--project", "/nope/missing.mmd", "diagram", "show"],
])
def test_missing_project_file_is_clean_error(args):
    result = CliRunner().invoke(cli, ["--json"] + args)
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert json.loads(result.output)["type"] == "file_not_found"
