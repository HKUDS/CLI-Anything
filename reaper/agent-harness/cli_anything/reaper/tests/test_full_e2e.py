"""End-to-end CLI tests for REAPER harness using Click test runner."""

import json
import pytest
from click.testing import CliRunner
from cli_anything.reaper.reaper_cli import cli


@pytest.fixture(autouse=True)
def reset_session():
    """Reset global session state before each test."""
    import cli_anything.reaper.reaper_cli as module
    module._session = None
    module._json_output = False
    yield
    module._session = None
    module._json_output = False


runner = CliRunner()


class TestProjectCLI:
    def test_project_new(self):
        result = runner.invoke(cli, ["project", "new", "--name", "Test", "--bpm", "140"])
        assert result.exit_code == 0
        assert "Test" in result.output

    def test_project_new_json(self):
        result = runner.invoke(cli, ["--json", "project", "new", "--name", "Jazz"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["name"] == "Jazz"

    def test_project_status(self):
        runner.invoke(cli, ["project", "new"])
        result = runner.invoke(cli, ["project", "status"])
        assert result.exit_code == 0
        assert "has_project" in result.output

    def test_project_info(self):
        runner.invoke(cli, ["project", "new", "--name", "InfoTest"])
        result = runner.invoke(cli, ["project", "info"])
        assert result.exit_code == 0
        assert "InfoTest" in result.output

    def test_project_bpm(self):
        runner.invoke(cli, ["project", "new"])
        result = runner.invoke(cli, ["project", "bpm", "170"])
        assert result.exit_code == 0

    def test_project_time_sig(self):
        runner.invoke(cli, ["project", "new"])
        result = runner.invoke(cli, ["project", "time-sig", "3/4"])
        assert result.exit_code == 0

    def test_project_undo_redo(self):
        runner.invoke(cli, ["project", "new"])
        runner.invoke(cli, ["track", "add", "--name", "A"])
        runner.invoke(cli, ["track", "add", "--name", "B"])
        result = runner.invoke(cli, ["--json", "track", "list"])
        data = json.loads(result.output)
        assert len(data) == 2
        runner.invoke(cli, ["project", "undo"])
        result = runner.invoke(cli, ["--json", "track", "list"])
        data = json.loads(result.output)
        assert len(data) == 1

    def test_project_save_open(self, tmp_path):
        path = str(tmp_path / "my_project.json")
        runner.invoke(cli, ["project", "new", "--name", "SaveMe"])
        runner.invoke(cli, ["track", "add", "--name", "Lead"])
        runner.invoke(cli, ["project", "save", path])
        import cli_anything.reaper.reaper_cli as module
        module._session = None
        result = runner.invoke(cli, ["project", "open", path])
        assert result.exit_code == 0
        result = runner.invoke(cli, ["--json", "track", "list"])
        data = json.loads(result.output)
        assert data[0]["name"] == "Lead"


class TestTrackCLI:
    def setup_method(self):
        runner.invoke(cli, ["project", "new"])

    def test_track_add(self):
        result = runner.invoke(cli, ["track", "add", "--name", "Drums", "--type", "audio"])
        assert result.exit_code == 0
        assert "Drums" in result.output

    def test_track_add_json(self):
        result = runner.invoke(cli, ["--json", "track", "add", "--name", "Bass"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["name"] == "Bass"

    def test_track_list(self):
        runner.invoke(cli, ["track", "add", "--name", "X"])
        runner.invoke(cli, ["track", "add", "--name", "Y"])
        result = runner.invoke(cli, ["--json", "track", "list"])
        data = json.loads(result.output)
        assert len(data) == 2

    def test_track_remove(self):
        runner.invoke(cli, ["track", "add", "--name", "Del"])
        result = runner.invoke(cli, ["track", "remove", "0"])
        assert result.exit_code == 0
        result = runner.invoke(cli, ["--json", "track", "list"])
        assert json.loads(result.output) == []

    def test_track_rename(self):
        runner.invoke(cli, ["track", "add", "--name", "Old"])
        runner.invoke(cli, ["track", "rename", "0", "New"])
        result = runner.invoke(cli, ["--json", "track", "list"])
        assert json.loads(result.output)[0]["name"] == "New"

    def test_track_mute(self):
        runner.invoke(cli, ["track", "add"])
        result = runner.invoke(cli, ["track", "mute", "0"])
        assert result.exit_code == 0
        result = runner.invoke(cli, ["--json", "track", "list"])
        assert json.loads(result.output)[0]["muted"]

    def test_track_mute_off(self):
        runner.invoke(cli, ["track", "add"])
        runner.invoke(cli, ["track", "mute", "0"])
        runner.invoke(cli, ["track", "mute", "0", "--off"])
        result = runner.invoke(cli, ["--json", "track", "list"])
        assert not json.loads(result.output)[0]["muted"]

    def test_track_volume(self):
        runner.invoke(cli, ["track", "add"])
        result = runner.invoke(cli, ["track", "volume", "0", "0.5"])
        assert result.exit_code == 0

    def test_track_pan(self):
        runner.invoke(cli, ["track", "add"])
        result = runner.invoke(cli, ["track", "pan", "0", "--", "-0.5"])
        assert result.exit_code == 0

    def test_track_color(self):
        runner.invoke(cli, ["track", "add"])
        result = runner.invoke(cli, ["track", "color", "0", "red"])
        assert result.exit_code == 0


class TestItemCLI:
    def setup_method(self):
        runner.invoke(cli, ["project", "new"])
        runner.invoke(cli, ["track", "add", "--name", "Audio"])

    def test_item_add(self):
        result = runner.invoke(cli, ["item", "add", "0", "--source", "kick.wav", "--position", "0.0"])
        assert result.exit_code == 0
        assert "kick.wav" in result.output

    def test_item_list(self):
        runner.invoke(cli, ["item", "add", "0", "--source", "kick.wav"])
        runner.invoke(cli, ["item", "add", "0", "--source", "snare.wav"])
        result = runner.invoke(cli, ["--json", "item", "list"])
        assert len(json.loads(result.output)) == 2

    def test_item_list_by_track(self):
        runner.invoke(cli, ["track", "add", "--name", "MIDI"])
        runner.invoke(cli, ["item", "add", "0", "--source", "audio.wav"])
        runner.invoke(cli, ["item", "add", "1", "--source", "piano.mid"])
        result = runner.invoke(cli, ["--json", "item", "list", "0"])
        data = json.loads(result.output)
        assert len(data) == 1
        assert data[0]["source"] == "audio.wav"

    def test_item_remove(self):
        runner.invoke(cli, ["item", "add", "0", "--source", "del.wav"])
        result = runner.invoke(cli, ["item", "remove", "0"])
        assert result.exit_code == 0

    def test_item_move(self):
        runner.invoke(cli, ["item", "add", "0", "--source", "audio.wav"])
        result = runner.invoke(cli, ["item", "move", "0", "5.0"])
        assert result.exit_code == 0

    def test_item_split(self):
        runner.invoke(cli, ["item", "add", "0", "--source", "audio.wav",
                             "--position", "0", "--length", "10"])
        result = runner.invoke(cli, ["item", "split", "0", "5.0"])
        assert result.exit_code == 0
        result = runner.invoke(cli, ["--json", "item", "list", "0"])
        assert len(json.loads(result.output)) == 2


class TestFXCLI:
    def setup_method(self):
        runner.invoke(cli, ["project", "new"])
        runner.invoke(cli, ["track", "add", "--name", "Lead"])

    def test_fx_add(self):
        result = runner.invoke(cli, ["fx", "add", "0", "--name", "ReaComp", "--type", "native"])
        assert result.exit_code == 0
        assert "ReaComp" in result.output

    def test_fx_list(self):
        runner.invoke(cli, ["fx", "add", "0", "--name", "ReaComp"])
        runner.invoke(cli, ["fx", "add", "0", "--name", "ReaEQ"])
        result = runner.invoke(cli, ["--json", "fx", "list", "0"])
        data = json.loads(result.output)
        assert len(data) == 2

    def test_fx_remove(self):
        runner.invoke(cli, ["fx", "add", "0", "--name", "ReaComp"])
        runner.invoke(cli, ["fx", "remove", "0", "0"])
        result = runner.invoke(cli, ["--json", "fx", "list", "0"])
        assert json.loads(result.output) == []

    def test_fx_enable_disable(self):
        runner.invoke(cli, ["fx", "add", "0", "--name", "ReaComp"])
        result = runner.invoke(cli, ["fx", "enable", "0", "0", "--off"])
        assert result.exit_code == 0

    def test_fx_param(self):
        runner.invoke(cli, ["fx", "add", "0", "--name", "ReaComp"])
        result = runner.invoke(cli, ["fx", "param", "0", "0", "--param", "threshold", "--value", "-18"])
        assert result.exit_code == 0


class TestMarkerCLI:
    def setup_method(self):
        runner.invoke(cli, ["project", "new"])

    def test_marker_add(self):
        result = runner.invoke(cli, ["marker", "add", "--name", "Intro", "--position", "0.0"])
        assert result.exit_code == 0
        assert "Intro" in result.output

    def test_marker_list(self):
        runner.invoke(cli, ["marker", "add", "--name", "A", "--position", "0"])
        runner.invoke(cli, ["marker", "add", "--name", "B", "--position", "10"])
        result = runner.invoke(cli, ["--json", "marker", "list"])
        data = json.loads(result.output)
        assert len(data) == 2

    def test_region_add(self):
        result = runner.invoke(cli, ["marker", "region", "--name", "Verse 1",
                                     "--start", "4.0", "--end", "20.0"])
        assert result.exit_code == 0

    def test_marker_remove(self):
        runner.invoke(cli, ["marker", "add", "--name", "Del", "--position", "0"])
        result = runner.invoke(cli, ["marker", "remove", "1"])
        assert result.exit_code == 0

    def test_marker_rename(self):
        runner.invoke(cli, ["marker", "add", "--name", "Old", "--position", "0"])
        runner.invoke(cli, ["marker", "rename", "1", "New"])
        result = runner.invoke(cli, ["--json", "marker", "list"])
        assert json.loads(result.output)[0]["name"] == "New"


class TestRenderCLI:
    def setup_method(self):
        runner.invoke(cli, ["project", "new"])

    def test_render_config_get(self):
        result = runner.invoke(cli, ["--json", "render", "config"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert "format" in data

    def test_render_config_set(self):
        result = runner.invoke(cli, ["render", "config", "--format", "flac",
                                     "--bit-depth", "16", "--output", "/tmp/out.flac"])
        assert result.exit_code == 0

    def test_render_summary(self):
        result = runner.invoke(cli, ["render", "summary"])
        assert result.exit_code == 0
        assert "WAV" in result.output or "FLAC" in result.output or "MP3" in result.output


class TestVersionCLI:
    def test_version(self):
        result = runner.invoke(cli, ["version"])
        assert result.exit_code == 0
        assert "1.0.0" in result.output
