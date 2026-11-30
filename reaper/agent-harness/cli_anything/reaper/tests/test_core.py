"""Unit tests for REAPER CLI core modules. No REAPER installation required."""

import pytest
from cli_anything.reaper.core import project as proj_mod
from cli_anything.reaper.core import tracks as track_mod
from cli_anything.reaper.core import items as item_mod
from cli_anything.reaper.core import fx as fx_mod
from cli_anything.reaper.core import markers as marker_mod
from cli_anything.reaper.core import render as render_mod
from cli_anything.reaper.core.session import Session


# ---------------------------------------------------------------------------
# project
# ---------------------------------------------------------------------------

class TestProject:
    def test_new_project_defaults(self):
        p = proj_mod.new_project()
        assert p["name"] == "Untitled"
        assert p["bpm"] == 120.0
        assert p["time_sig_num"] == 4
        assert p["time_sig_denom"] == 4
        assert p["sample_rate"] == 44100
        assert p["tracks"] == []
        assert p["markers"] == []
        assert "metadata" in p

    def test_new_project_custom(self):
        p = proj_mod.new_project("My Track", bpm=140, time_sig_num=3, time_sig_denom=4, sample_rate=48000)
        assert p["name"] == "My Track"
        assert p["bpm"] == 140.0
        assert p["time_sig_num"] == 3
        assert p["sample_rate"] == 48000

    def test_new_project_invalid_bpm(self):
        with pytest.raises(ValueError):
            proj_mod.new_project(bpm=0)

    def test_new_project_invalid_sample_rate(self):
        with pytest.raises(ValueError):
            proj_mod.new_project(sample_rate=12345)

    def test_new_project_invalid_time_sig(self):
        with pytest.raises(ValueError):
            proj_mod.new_project(time_sig_denom=7)

    def test_set_bpm(self):
        p = proj_mod.new_project()
        proj_mod.set_bpm(p, 170)
        assert p["bpm"] == 170

    def test_set_bpm_invalid(self):
        p = proj_mod.new_project()
        with pytest.raises(ValueError):
            proj_mod.set_bpm(p, -10)

    def test_set_time_signature(self):
        p = proj_mod.new_project()
        proj_mod.set_time_signature(p, 7, 8)
        assert p["time_sig_num"] == 7
        assert p["time_sig_denom"] == 8

    def test_get_info(self):
        p = proj_mod.new_project("Test")
        info = proj_mod.get_info(p)
        assert info["name"] == "Test"
        assert info["tracks"] == 0


# ---------------------------------------------------------------------------
# tracks
# ---------------------------------------------------------------------------

class TestTracks:
    def setup_method(self):
        self.project = proj_mod.new_project()

    def test_add_track_defaults(self):
        t = track_mod.add_track(self.project)
        assert t["id"] == 0
        assert t["type"] == "audio"
        assert t["volume"] == 1.0
        assert t["pan"] == 0.0
        assert not t["muted"]
        assert not t["soloed"]
        assert not t["armed"]
        assert t["fx"] == []
        assert t["items"] == []

    def test_add_track_custom(self):
        t = track_mod.add_track(self.project, name="Bass", track_type="audio", pan=-0.5)
        assert t["name"] == "Bass"
        assert t["pan"] == -0.5

    def test_add_multiple_tracks_unique_ids(self):
        t1 = track_mod.add_track(self.project)
        t2 = track_mod.add_track(self.project)
        t3 = track_mod.add_track(self.project)
        assert len({t1["id"], t2["id"], t3["id"]}) == 3

    def test_add_track_invalid_type(self):
        with pytest.raises(ValueError):
            track_mod.add_track(self.project, track_type="invalid")

    def test_add_track_invalid_volume(self):
        with pytest.raises(ValueError):
            track_mod.add_track(self.project, volume=5.0)

    def test_add_track_invalid_pan(self):
        with pytest.raises(ValueError):
            track_mod.add_track(self.project, pan=2.0)

    def test_remove_track(self):
        t = track_mod.add_track(self.project, name="Del")
        track_mod.remove_track(self.project, t["id"])
        assert len(self.project["tracks"]) == 0

    def test_remove_track_not_found(self):
        with pytest.raises(KeyError):
            track_mod.remove_track(self.project, 99)

    def test_rename_track(self):
        t = track_mod.add_track(self.project)
        track_mod.rename_track(self.project, t["id"], "Renamed")
        assert track_mod.get_track(self.project, t["id"])["name"] == "Renamed"

    def test_mute_solo_arm(self):
        t = track_mod.add_track(self.project)
        track_mod.set_mute(self.project, t["id"], True)
        track_mod.set_solo(self.project, t["id"], True)
        track_mod.set_arm(self.project, t["id"], True)
        tr = track_mod.get_track(self.project, t["id"])
        assert tr["muted"]
        assert tr["soloed"]
        assert tr["armed"]

    def test_set_volume(self):
        t = track_mod.add_track(self.project)
        track_mod.set_volume(self.project, t["id"], 0.5)
        assert track_mod.get_track(self.project, t["id"])["volume"] == 0.5

    def test_set_volume_invalid(self):
        t = track_mod.add_track(self.project)
        with pytest.raises(ValueError):
            track_mod.set_volume(self.project, t["id"], -1.0)

    def test_set_pan(self):
        t = track_mod.add_track(self.project)
        track_mod.set_pan(self.project, t["id"], -1.0)
        assert track_mod.get_track(self.project, t["id"])["pan"] == -1.0

    def test_color_named(self):
        t = track_mod.add_track(self.project)
        track_mod.set_color(self.project, t["id"], "red")
        assert track_mod.get_track(self.project, t["id"])["color"] == "#FF0000"

    def test_list_tracks(self):
        track_mod.add_track(self.project, name="A")
        track_mod.add_track(self.project, name="B")
        lst = track_mod.list_tracks(self.project)
        assert len(lst) == 2
        assert lst[0]["name"] == "A"


# ---------------------------------------------------------------------------
# items
# ---------------------------------------------------------------------------

class TestItems:
    def setup_method(self):
        self.project = proj_mod.new_project()
        self.track = track_mod.add_track(self.project, name="Audio")

    def test_add_item(self):
        it = item_mod.add_item(self.project, self.track["id"], "audio.wav", position=0.0)
        assert it["source"] == "audio.wav"
        assert it["position"] == 0.0
        assert it["name"] == "audio.wav"

    def test_add_item_custom_name(self):
        it = item_mod.add_item(self.project, self.track["id"], "audio.wav", name="Kick")
        assert it["name"] == "Kick"

    def test_add_item_invalid_position(self):
        with pytest.raises(ValueError):
            item_mod.add_item(self.project, self.track["id"], "audio.wav", position=-1)

    def test_add_item_invalid_volume(self):
        with pytest.raises(ValueError):
            item_mod.add_item(self.project, self.track["id"], "audio.wav", volume=5.0)

    def test_remove_item(self):
        it = item_mod.add_item(self.project, self.track["id"], "del.wav")
        item_mod.remove_item(self.project, it["id"])
        assert item_mod.list_items(self.project, self.track["id"]) == []

    def test_move_item(self):
        it = item_mod.add_item(self.project, self.track["id"], "audio.wav", position=0)
        item_mod.move_item(self.project, it["id"], 10.0)
        lst = item_mod.list_items(self.project, self.track["id"])
        assert lst[0]["position"] == 10.0

    def test_split_item(self):
        it = item_mod.add_item(self.project, self.track["id"], "audio.wav", position=0, length=10.0)
        new_it = item_mod.split_item(self.project, it["id"], 4.0)
        lst = item_mod.list_items(self.project, self.track["id"])
        assert len(lst) == 2
        assert any(x["length"] == 4.0 for x in lst)
        assert any(x["length"] == 6.0 for x in lst)

    def test_split_item_invalid_position(self):
        it = item_mod.add_item(self.project, self.track["id"], "audio.wav", position=5, length=5)
        with pytest.raises(ValueError):
            item_mod.split_item(self.project, it["id"], 3.0)  # before item start


# ---------------------------------------------------------------------------
# fx
# ---------------------------------------------------------------------------

class TestFX:
    def setup_method(self):
        self.project = proj_mod.new_project()
        self.track = track_mod.add_track(self.project)

    def test_add_fx(self):
        f = fx_mod.add_fx(self.project, self.track["id"], "ReaComp", "native")
        assert f["name"] == "ReaComp"
        assert f["enabled"]
        assert f["params"] == {}

    def test_add_fx_invalid_type(self):
        with pytest.raises(ValueError):
            fx_mod.add_fx(self.project, self.track["id"], "X", fx_type="bad")

    def test_remove_fx(self):
        f = fx_mod.add_fx(self.project, self.track["id"], "ReaEQ")
        fx_mod.remove_fx(self.project, self.track["id"], f["id"])
        assert fx_mod.list_fx(self.project, self.track["id"]) == []

    def test_enable_disable_fx(self):
        f = fx_mod.add_fx(self.project, self.track["id"], "ReaComp")
        fx_mod.set_fx_enabled(self.project, self.track["id"], f["id"], False)
        lst = fx_mod.list_fx(self.project, self.track["id"])
        assert not lst[0]["enabled"]

    def test_set_fx_param(self):
        f = fx_mod.add_fx(self.project, self.track["id"], "ReaComp")
        fx_mod.set_fx_param(self.project, self.track["id"], f["id"], "threshold", -18.0)
        lst = fx_mod.list_fx(self.project, self.track["id"])
        assert lst[0]["params"]["threshold"] == -18.0

    def test_set_fx_preset(self):
        f = fx_mod.add_fx(self.project, self.track["id"], "ReaComp")
        fx_mod.set_fx_preset(self.project, self.track["id"], f["id"], "Drum Bus")
        lst = fx_mod.list_fx(self.project, self.track["id"])
        assert lst[0]["preset"] == "Drum Bus"

    def test_move_fx(self):
        f1 = fx_mod.add_fx(self.project, self.track["id"], "ReaComp")
        f2 = fx_mod.add_fx(self.project, self.track["id"], "ReaEQ")
        fx_mod.move_fx(self.project, self.track["id"], f1["id"], 1)
        lst = fx_mod.list_fx(self.project, self.track["id"])
        assert lst[0]["name"] == "ReaEQ"
        assert lst[1]["name"] == "ReaComp"


# ---------------------------------------------------------------------------
# markers
# ---------------------------------------------------------------------------

class TestMarkers:
    def setup_method(self):
        self.project = proj_mod.new_project()

    def test_add_marker(self):
        m = marker_mod.add_marker(self.project, "Intro", 0.0)
        assert m["name"] == "Intro"
        assert m["position"] == 0.0

    def test_add_region(self):
        r = marker_mod.add_region(self.project, "Verse 1", 4.0, 20.0)
        assert r["end"] == 20.0
        assert "regions" in self.project

    def test_add_region_invalid(self):
        with pytest.raises(ValueError):
            marker_mod.add_region(self.project, "Bad", 10.0, 5.0)

    def test_remove_marker(self):
        m = marker_mod.add_marker(self.project, "Del", 0.0)
        marker_mod.remove_marker(self.project, m["id"])
        assert self.project["markers"] == []

    def test_rename_marker(self):
        m = marker_mod.add_marker(self.project, "Old", 0.0)
        marker_mod.rename_marker(self.project, m["id"], "New")
        assert self.project["markers"][0]["name"] == "New"

    def test_list_sorted(self):
        marker_mod.add_marker(self.project, "B", 10.0)
        marker_mod.add_marker(self.project, "A", 2.0)
        lst = marker_mod.list_markers(self.project)
        assert lst[0]["name"] == "A"
        assert lst[1]["name"] == "B"


# ---------------------------------------------------------------------------
# render
# ---------------------------------------------------------------------------

class TestRender:
    def setup_method(self):
        self.project = proj_mod.new_project()

    def test_get_render_config(self):
        cfg = render_mod.get_render_config(self.project)
        assert cfg["format"] == "wav"
        assert cfg["bit_depth"] == 24

    def test_set_render_config(self):
        render_mod.set_render_config(self.project, fmt="flac", bit_depth=16, channels=1)
        cfg = render_mod.get_render_config(self.project)
        assert cfg["format"] == "flac"
        assert cfg["bit_depth"] == 16
        assert cfg["channels"] == 1

    def test_invalid_format(self):
        with pytest.raises(ValueError):
            render_mod.set_render_config(self.project, fmt="exe")

    def test_invalid_bit_depth(self):
        with pytest.raises(ValueError):
            render_mod.set_render_config(self.project, bit_depth=8)

    def test_render_summary(self):
        render_mod.set_render_config(self.project, output_path="out.wav")
        s = render_mod.render_summary(self.project)
        assert "WAV" in s
        assert "out.wav" in s


# ---------------------------------------------------------------------------
# session
# ---------------------------------------------------------------------------

class TestSession:
    def test_new_session_no_project(self):
        s = Session()
        assert not s.has_project()
        with pytest.raises(RuntimeError):
            s.get_project()

    def test_set_and_get_project(self):
        s = Session()
        p = proj_mod.new_project("Test")
        s.set_project(p)
        assert s.has_project()
        assert s.get_project()["name"] == "Test"

    def test_snapshot_and_undo(self):
        s = Session()
        p = proj_mod.new_project()
        s.set_project(p)
        s.snapshot("before rename")
        track_mod.add_track(s.get_project(), name="A")
        s.snapshot("add track")
        track_mod.add_track(s.get_project(), name="B")
        assert len(s.get_project()["tracks"]) == 2
        s.undo()
        assert len(s.get_project()["tracks"]) == 1

    def test_undo_nothing(self):
        s = Session()
        s.set_project(proj_mod.new_project())
        with pytest.raises(RuntimeError):
            s.undo()

    def test_redo(self):
        s = Session()
        p = proj_mod.new_project()
        s.set_project(p)
        s.snapshot("before")
        track_mod.add_track(s.get_project(), name="A")
        s.snapshot("add A")
        track_mod.add_track(s.get_project(), name="B")
        s.undo()
        assert len(s.get_project()["tracks"]) == 1
        s.redo()
        assert len(s.get_project()["tracks"]) == 2

    def test_modified_flag(self):
        s = Session()
        p = proj_mod.new_project()
        s.set_project(p)
        assert not s._modified
        s.snapshot("change")
        assert s._modified

    def test_save_and_reload(self, tmp_path):
        s = Session()
        p = proj_mod.new_project("SaveTest")
        s.set_project(p)
        track_mod.add_track(p, name="Vocals")
        path = str(tmp_path / "test.json")
        s.save(path)
        p2 = proj_mod.open_project(path)
        assert p2["name"] == "SaveTest"
        assert len(p2["tracks"]) == 1
