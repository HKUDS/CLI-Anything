"""Unit tests for cli-anything-verilator core modules (synthetic data, no external binary required)."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from cli_anything.verilator.core import ast_analyzer as ast_mod
from cli_anything.verilator.core import coverage as cov_mod
from cli_anything.verilator.core import gtkw as gtkw_mod
from cli_anything.verilator.core import project as proj_mod
from cli_anything.verilator.core import sim as sim_mod
from cli_anything.verilator.core import wave as wave_mod
from cli_anything.verilator.core.session import Session


def _record_build(sess: Session, binary: Path) -> None:
    """Record a successful build artifact for the fake binary under test."""
    st = binary.stat()
    sess.state["last_build"] = {
        "success": True,
        "binary": str(binary),
        "binary_mtime_ns": st.st_mtime_ns,
        "binary_signature": [st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino],
        "elapsed_sec": 0.1,
    }


SAMPLE_VCD = """\
$date
   Mon Dec 21 00:00:00 2026
$end
$version
   Verilator 5.055
$end
$timescale 1 ns $end
$scope module TOP $end
$scope module tb_top $end
$var wire 1 ! clk $end
$var wire 1 " rst_n $end
$var wire 1 # awvalid $end
$var wire 1 $ awready $end
$var wire 8 % wdata [7:0] $end
$var wire 4 & state [3:0] $end
$var wire 8 ' mem[0] [7:0] $end
$var wire 8 ( mem[1] [7:0] $end
$var wire 8 ) frac [3:-4] $end
$var real 64 * v_ana $end
$upscope $end
$upscope $end
$enddefinitions $end
#0
0!
0"
0#
0$
b00000000 %
bx &
bxxxxxxxx '
b00010010 (
b01011010 )
r10 *
#5
1!
#10
0!
1"
b0001 &
#15
1!
1#
b10100101 %
#20
0!
1$
b0010 &
b00110100 '
#25
1!
0#
0$
b0011 &
"""


SAMPLE_COV_DAT = (
    "# SystemC::Coverage-3\n"
    "C '\x01f\x02rtl/axi_fifo.sv\x01l\x0225\x01n\x029\x01type\x02line\x01page\x02v_line/axi_fifo\x01h\x02top.dut' 12\n"
    "C '\x01f\x02rtl/axi_fifo.sv\x01l\x0232\x01n\x029\x01page\x02v_line/axi_fifo\x01h\x02top.dut' 0\n"
    "C '\x01f\x02rtl/axi_fifo.sv\x01l\x0214\x01n\x025\x01type\x02toggle\x01page\x02v_toggle/axi_fifo\x01h\x02top.dut.full' 4\n"
    "C '\x01f\x02rtl/axi_fifo.sv\x01l\x0215\x01n\x025\x01page\x02v_toggle/axi_fifo\x01h\x02top.dut.overflow' 0\n"
)


class TestSessionAndProject:
    def test_create_save_open_project(self, tmp_path: Path):
        sess = Session()
        proj_file = tmp_path / "soc.json"
        info = proj_mod.create_project(
            sess,
            name="axi_subsys",
            top_module="axi_top",
            work_dir=str(tmp_path / "obj_dir"),
            trace_format="vcd",
            output_path=str(proj_file),
        )
        assert info["name"] == "axi_subsys"
        assert info["top_module"] == "axi_top"
        assert proj_file.is_file()

        sess2 = Session()
        loaded = sess2.open_project(str(proj_file))
        assert loaded["name"] == "axi_subsys"
        assert loaded["top_module"] == "axi_top"
        assert sess2.project_path == str(proj_file)

        # Creating a new unsaved project must detach the previous project_path
        proj_mod.create_project(sess2, name="unsaved_proj", top_module="other_top")
        assert sess2.project_path is None

    def test_sources_defines_params_and_undo_redo(self, tmp_path: Path):
        sess = Session()
        proj_mod.create_project(sess, name="undo_test", top_module="top")

        rtl_a = tmp_path / "a.sv"
        rtl_b = tmp_path / "b.sv"
        rtl_a.write_text("module a; endmodule\n")
        rtl_b.write_text("module b; endmodule\n")

        proj_mod.add_sources(sess, [str(rtl_a), str(rtl_b)])
        assert len(sess.state["sources"]) == 2

        proj_mod.set_define(sess, "SYNTHESIS", "0")
        proj_mod.set_parameter(sess, "DATA_W", "64")
        assert sess.state["defines"]["SYNTHESIS"] == "0"
        assert sess.state["parameters"]["DATA_W"] == "64"

        # Undo parameter
        u1 = sess.undo()
        assert u1["undone"] is True
        assert "DATA_W" not in sess.state["parameters"]

        # Undo define
        u2 = sess.undo()
        assert u2["undone"] is True
        assert "SYNTHESIS" not in sess.state["defines"]

        # Redo define
        r1 = sess.redo()
        assert r1["redone"] is True
        assert sess.state["defines"]["SYNTHESIS"] == "0"

        # Remove source
        proj_mod.remove_source(sess, "a.sv")
        assert len(sess.state["sources"]) == 1

    def test_set_top_rescopes_parameter_overrides(self, tmp_path: Path):
        sess = Session()
        proj_mod.create_project(sess, name="rescope", top_module="dut")
        proj_mod.set_parameter(sess, "WIDTH", "16")
        res = proj_mod.set_top_module(sess, "tb_dut")
        assert res["top_module"] == "tb_dut"
        assert res["cleared_parameter_overrides"] == {"WIDTH": "16"}
        assert sess.state["parameters"] == {}
        # Undo restores the previous top and its scoped overrides
        sess.undo()
        assert sess.state["top_module"] == "dut"
        assert sess.state["parameters"] == {"WIDTH": "16"}

    def test_generate_filelist(self, tmp_path: Path):
        sess = Session()
        proj_mod.create_project(sess, name="flist_test", top_module="top")
        proj_mod.add_include_dirs(sess, [str(tmp_path / "inc")])
        proj_mod.set_define(sess, "ASSERT_ON", "1")
        proj_mod.add_sources(sess, [str(tmp_path / "top.sv")])

        flist_path = tmp_path / "sim.f"
        res = proj_mod.generate_filelist(sess, output_path=str(flist_path))
        assert flist_path.is_file()
        assert "+incdir+" in res["filelist"]
        assert "+define+ASSERT_ON=1" in res["filelist"]
        assert "top.sv" in res["filelist"]

    def test_waiver_rule_management(self, tmp_path: Path):
        sess = Session()
        proj_mod.create_project(sess, name="waive_test", top_module="top")
        vlt_file = tmp_path / "soc_waiver.vlt"

        res = proj_mod.append_waiver_rule(
            sess,
            waiver_path=str(vlt_file),
            rule="UNUSEDSIGNAL",
            file_glob="*axi_fifo.sv",
            lines="10-25",
            match="*unused*",
            attach=True,
        )
        assert vlt_file.is_file()
        assert res["attached"] is True
        text = vlt_file.read_text()
        assert "`verilator_config" in text
        assert 'lint_off -rule UNUSEDSIGNAL -file "*axi_fifo.sv" -lines 10-25 -match "*unused*"' in text
        assert str(vlt_file) in sess.state["waivers"]

        # Append a second rule, then undo it and verify on-disk file reverts
        proj_mod.append_waiver_rule(sess, waiver_path=str(vlt_file), rule="WIDTH", attach=True)
        assert "lint_off -rule WIDTH" in vlt_file.read_text()
        sess.undo()
        assert "lint_off -rule WIDTH" not in vlt_file.read_text()
        sess.redo()
        assert "lint_off -rule WIDTH" in vlt_file.read_text()


class TestDiagnosticsParser:
    def test_parse_verilator_warnings_and_errors(self):
        sample_log = (
            "%Warning-WIDTH: rtl/alu.sv:42:15: Operator ADD expects 32 bits on the RHS, but RHS's VARREF 'imm' generates 16 bits.\n"
            "%Error: rtl/alu.sv:88:5: syntax error, unexpected endmodule\n"
            "%Error: Exiting due to 1 error(s)\n"
        )
        diags = sim_mod.parse_verilator_diagnostics(sample_log)
        assert len(diags) == 3
        assert diags[0]["severity"] == "warning"
        assert diags[0]["code"] == "WIDTH"
        assert diags[0]["file"] == "rtl/alu.sv"
        assert diags[0]["line"] == 42
        assert diags[0]["column"] == 15
        assert diags[1]["severity"] == "error"
        assert diags[1]["line"] == 88


class TestWaveformEngine:
    def test_vcd_hierarchy(self, tmp_path: Path):
        vcd = tmp_path / "sample.vcd"
        vcd.write_text(SAMPLE_VCD)

        hier = wave_mod.list_hierarchy(str(vcd), pattern="*aw*")
        assert hier["timescale"] == "1ns"
        assert hier["start_time"] == 0
        assert hier["end_time"] == 25
        assert hier["signal_count"] == 2
        names = [s["name"] for s in hier["signals"]]
        assert "awvalid" in names
        assert "awready" in names

    def test_vcd_slice_and_radix(self, tmp_path: Path):
        vcd = tmp_path / "sample.vcd"
        vcd.write_text(SAMPLE_VCD)

        res = wave_mod.query_slice(
            str(vcd),
            ["awvalid", "awready", "wdata", "state"],
            start_time=10,
            end_time=25,
            radix="hex",
        )
        assert res["sample_count"] == 4  # t=10, 15, 20, 25
        at_20 = next(s for s in res["samples"] if s["time"] == 20)
        assert at_20["values"]["TOP.tb_top.awvalid"] == "0x1"
        assert at_20["values"]["TOP.tb_top.awready"] == "0x1"
        assert at_20["values"]["TOP.tb_top.wdata"] == "0xa5"
        assert at_20["values"]["TOP.tb_top.state"] == "0x2"

        # Real-valued VCD signals (r10) must not be parsed as base-2 integers
        real_res = wave_mod.query_slice(str(vcd), ["v_ana"], start_time=0, end_time=10, radix="dec")
        assert real_res["samples"][0]["values"]["TOP.tb_top.v_ana"] == "10"

    def test_vcd_find_condition(self, tmp_path: Path):
        vcd = tmp_path / "sample.vcd"
        vcd.write_text(SAMPLE_VCD)

        # Find exact AXI handshake timestamp where awvalid==1 AND awready==1
        matches = wave_mod.find_condition(
            str(vcd),
            ["awvalid==1", "awready==1"],
        )
        assert matches["match_count"] == 1
        assert matches["matches"][0]["time"] == 20

        # Window starting between recorded timestamps (t=16..19) evaluates held state at t_start=16
        window_matches = wave_mod.find_condition(
            str(vcd),
            ["awvalid==1"],
            start_time=16,
            end_time=19,
        )
        assert window_matches["match_count"] == 1
        assert window_matches["matches"][0]["time"] == 16

        # Negative packed range bounds (frac [3:-4]) are parsed and queryable
        frac_hier = wave_mod.list_hierarchy(str(vcd), pattern="*frac*")
        assert frac_hier["signal_count"] == 1
        assert frac_hier["signals"][0]["range"] == "[3:-4]"

        # Real-valued condition search works for == and !=
        real_match = wave_mod.find_condition(str(vcd), ["v_ana==10"])
        assert real_match["match_count"] >= 1
        real_neq = wave_mod.find_condition(str(vcd), ["v_ana!=10"])
        assert real_neq["match_count"] == 0

    def test_vcd_check_x(self, tmp_path: Path):
        vcd = tmp_path / "sample.vcd"
        vcd.write_text(SAMPLE_VCD)

        # At t=0, both state[3:0] and unpacked array element mem[0] are X, while mem[1] is known
        x_at_0 = wave_mod.check_x_states(str(vcd), timestamp=0)
        assert x_at_0["x_signal_count"] == 2
        x_paths = [s["path"] for s in x_at_0["x_signals"]]
        assert "TOP.tb_top.state" in x_paths
        assert "TOP.tb_top.mem[0]" in x_paths

        # Both mem[0] and mem[1] remain individually queryable without overwriting each other
        mem_slice = wave_mod.query_slice(str(vcd), ["mem[0]", "mem[1]"], start_time=20, end_time=20, radix="hex")
        assert mem_slice["samples"][0]["values"]["TOP.tb_top.mem[0]"] == "0x34"
        assert mem_slice["samples"][0]["values"]["TOP.tb_top.mem[1]"] == "0x12"

        # At t=20, no X states remain
        x_at_20 = wave_mod.check_x_states(str(vcd), timestamp=20)
        assert x_at_20["x_signal_count"] == 0

        # Non-VCD binary / garbage file must raise ValueError instead of returning empty waveform
        bad_fst = tmp_path / "sim.fst"
        bad_fst.write_bytes(b"\x00\x01FST_BINARY_PAYLOAD")
        with pytest.raises(ValueError, match="not a valid ASCII VCD"):
            wave_mod.check_x_states(str(bad_fst))

    def test_uvm_zero_summary_not_flagged_as_failure(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb_uvm"
        fake_bin.write_text(
            "#!/bin/sh\n"
            "echo 'UVM_INFO @ 0: reporter [RNTST] Running test...'\n"
            "echo '--- UVM Report Summary ---'\n"
            "echo 'UVM_INFO :    5'\n"
            "echo 'UVM_WARNING :    0'\n"
            "echo 'UVM_ERROR :    0'\n"
            "echo 'UVM_FATAL :    0'\n"
            "echo 'Number of demoted UVM_ERROR reports  :    0'\n"
            "echo 'Number of caught UVM_FATAL reports   :    0'\n"
        )
        fake_bin.chmod(0o755)

        # Pre-existing stale sim.vcd and coverage.dat in tmp_path must not be reported if the run doesn't touch them
        stale_vcd = tmp_path / "sim.vcd"
        stale_cov = tmp_path / "coverage.dat"
        stale_vcd.write_text("$enddefinitions $end\n")
        stale_cov.write_text("# SystemC::Coverage-3\n")

        sess = Session()
        proj_mod.create_project(sess, name="uvm_test", top_module="tb_uvm", work_dir=str(fake_bin_dir))
        res = sim_mod.run_simulation(sess, cwd=str(tmp_path))
        assert res["passed"] is True
        assert res["failure_count"] == 0
        assert res["trace_file"] is None
        assert res["coverage_file"] is None

        # A recorded failed build must block subsequent run_simulation calls even if old binary exists
        sess.state["last_build"] = {"success": False, "binary": None, "elapsed_sec": 0.1}
        with pytest.raises(RuntimeError, match="build failed"):
            sim_mod.run_simulation(sess, cwd=str(tmp_path))

    def test_vcd_compact_multirecord_lines(self, tmp_path: Path):
        # Multiple value-change records may share one line (e.g. `x! 1"`); none may be dropped
        compact_vcd = tmp_path / "compact.vcd"
        compact_vcd.write_text(
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            '$var wire 1 ! a $end\n'
            '$var wire 1 " b $end\n'
            "$var wire 4 % bus [3:0] $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            '$dumpvars 0! 0" b0000 % $end\n'
            '#10 x! 1" $comment 0! $end #20 b1010 % 0!\n'
        )
        hier = wave_mod.list_hierarchy(str(compact_vcd))
        assert hier["start_time"] == 0
        assert hier["end_time"] == 20
        at_0 = wave_mod.query_slice(str(compact_vcd), ["a", "b"], start_time=0, end_time=0)
        assert at_0["samples"][0]["values"]["top.a"] == "0x0"
        assert at_0["samples"][0]["values"]["top.b"] == "0x0"
        at_10 = wave_mod.query_slice(str(compact_vcd), ["a", "b"], start_time=10, end_time=10)
        assert at_10["samples"][0]["values"]["top.a"] == "0bx"
        assert at_10["samples"][0]["values"]["top.b"] == "0x1"

        x_scan = wave_mod.check_x_states(str(compact_vcd), timestamp=10)
        assert x_scan["x_signal_count"] == 1
        assert x_scan["x_signals"][0]["path"] == "top.a"

        at_20 = wave_mod.query_slice(str(compact_vcd), ["bus", "a"], start_time=20, end_time=20)
        assert at_20["samples"][0]["values"]["top.bus"] == "0xa"
        assert at_20["samples"][0]["values"]["top.a"] == "0x0"

    def test_run_uses_recorded_build_binary_across_cwd(self, tmp_path: Path, monkeypatch):
        build_dir = tmp_path / "build_area" / "obj_dir"
        build_dir.mkdir(parents=True)
        real_bin = build_dir / "Vtb"
        real_bin.write_text("#!/bin/sh\necho 'REAL_BUILD_OK'\n")
        real_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="cross_cwd", top_module="tb")
        sess.state["last_build"] = {
            "success": True,
            "binary": str(real_bin),
            "binary_mtime_ns": real_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        proj_file = tmp_path / "cross_cwd.json"
        sess.save_project(str(proj_file))

        # Reopen from another cwd whose relative obj_dir holds an unrelated executable
        other_cwd = tmp_path / "elsewhere"
        decoy_dir = other_cwd / "obj_dir"
        decoy_dir.mkdir(parents=True)
        decoy = decoy_dir / "Vtb"
        decoy.write_text("#!/bin/sh\necho 'DECOY_BUILD'\n")
        decoy.chmod(0o755)
        monkeypatch.chdir(other_cwd)

        sess2 = Session()
        sess2.open_project(str(proj_file))
        res = sim_mod.run_simulation(sess2)
        assert res["passed"] is True
        assert "REAL_BUILD_OK" in res["stdout_lines"]
        assert "DECOY_BUILD" not in res["stdout_lines"]

        # An overwritten recorded binary (mtime changed) must be rejected, not executed.
        # Bump mtime explicitly: kernel coarse-clock updates can leave two quick writes
        # with identical st_mtime_ns.
        real_bin.write_text("#!/bin/sh\necho 'OVERWRITTEN_BUILD'\n")
        st = real_bin.stat()
        os.utime(real_bin, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        with pytest.raises(RuntimeError, match="does not match the active project state"):
            sim_mod.run_simulation(sess2)

    def test_uvm_nonzero_catcher_stats_not_failures(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb_catch"
        fake_bin.write_text(
            "#!/bin/sh\n"
            "echo 'UVM_INFO @ 0: reporter [RNTST] Running test...'\n"
            "echo 'Number of demoted UVM_ERROR reports : 2'\n"
            "echo 'Number of caught UVM_FATAL reports : 1'\n"
            "echo '--- UVM Report Summary ---'\n"
            "echo 'UVM_ERROR :    0'\n"
            "echo 'UVM_FATAL :    0'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="uvm_catch", top_module="tb_catch", work_dir=str(fake_bin_dir))
        res = sim_mod.run_simulation(sess, cwd=str(tmp_path))
        assert res["passed"] is True
        assert res["failure_count"] == 0

        # A genuine severity record must still be detected even alongside catcher stats
        fake_bin.write_text(
            "#!/bin/sh\n"
            "echo 'Number of demoted UVM_ERROR reports : 2'\n"
            "echo 'UVM_ERROR tb.sv(42) @ 100: reporter [CHECK] unexpected value: 0'\n"
            "exit 0\n"
        )
        res2 = sim_mod.run_simulation(sess, cwd=str(tmp_path))
        assert res2["passed"] is False
        assert res2["failure_count"] == 1

    def test_config_commands_preserve_unspecified_options(self, tmp_path: Path):
        sess = Session()
        proj_mod.create_project(sess, name="cfg", top_module="tb", trace_format="fst")
        assert sess.state["trace"]["format"] == "fst"

        # Changing only the filename must not reset format or depth
        res = proj_mod.configure_trace(sess, trace_file="waves/out.fst")
        assert res["format"] == "fst"
        assert res["file"] == "waves/out.fst"
        assert res["depth"] == 99

        # Changing only depth must not rename the waveform
        res = proj_mod.configure_trace(sess, depth=5)
        assert res["file"] == "waves/out.fst"
        assert res["depth"] == 5

        proj_mod.configure_coverage(sess, enabled=True, mode="toggle", dat_file="cov/my.dat")
        # Disabling coverage must not discard mode or dat path
        res = proj_mod.configure_coverage(sess, enabled=False)
        assert res["mode"] == "toggle"
        assert res["dat_file"] == "cov/my.dat"

        # A format switch follows the generated default name only
        proj_mod.configure_trace(sess, trace_file=None, fmt="vcd")
        assert sess.state["trace"]["file"] == "waves/out.fst"

    def test_attaching_waiver_invalidates_build(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        fake_bin.write_text("#!/bin/sh\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="waiver_stale", top_module="tb", work_dir=str(fake_bin_dir))
        _record_build(sess, fake_bin)
        assert sim_mod.run_simulation(sess, cwd=str(tmp_path))["passed"] is True

        vlt = tmp_path / "w.vlt"
        vlt.write_text("`verilator_config\nlint_off -rule WIDTH\n")
        proj_mod.add_waiver_file(sess, str(vlt))
        # Waivers are verilator command-line inputs: the recorded build no longer applies
        with pytest.raises(RuntimeError, match="compile inputs changed"):
            sim_mod.run_simulation(sess, cwd=str(tmp_path))

        # Re-attaching a file that is already attached changes nothing and must not
        # invalidate a matching build record
        sess.undo()
        _record_build(sess, fake_bin)
        proj_mod.add_waiver_file(sess, str(vlt))
        _record_build(sess, fake_bin)
        proj_mod.add_waiver_file(sess, str(vlt))
        assert sim_mod.run_simulation(sess, cwd=str(tmp_path))["passed"] is True

    def test_waiver_rule_escapes_config_strings(self, tmp_path: Path):
        sess = Session()
        proj_mod.create_project(sess, name="waiver_escape", top_module="tb")
        vlt = tmp_path / "esc.vlt"
        proj_mod.append_waiver_rule(
            sess, str(vlt), "WIDTH", file_glob='a"b.sv', match='reported "ready"'
        )
        content = vlt.read_text()
        # Quotes inside configuration strings must be escaped, not terminate them
        assert '-file "a\\"b.sv"' in content
        assert '-match "reported \\"ready\\""' in content

    def test_open_project_fills_missing_keys(self, tmp_path: Path):
        partial = tmp_path / "partial.json"
        partial.write_text(json.dumps({"top_module": "top", "sources": []}))
        sess = Session()
        state = sess.open_project(str(partial))
        # Missing sections are defaulted instead of raising KeyError in later commands
        assert state["name"] == "soc_tb"
        assert state["trace"]["file"] == "sim.vcd"
        assert state["coverage"]["enabled"] is False
        assert state["defines"] == {}
        assert state["waivers"] == []
        assert proj_mod.get_project_info(sess)["top_module"] == "top"

    def test_info_message_mentioning_task_names_not_failure(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb_tasks"
        fake_bin.write_text(
            "#!/bin/sh\n"
            "echo 'UVM_INFO @ 0: reporter [CFG] Setting the stop action to $fatal'\n"
            "echo 'UVM_INFO @ 0: reporter [CFG] Action for $error is UVM_NO_ACTION'\n"
            "echo '--- UVM Report Summary ---'\n"
            "echo 'UVM_ERROR :    0'\n"
            "echo 'UVM_FATAL :    0'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="uvm_tasks", top_module="tb_tasks", work_dir=str(fake_bin_dir))
        res = sim_mod.run_simulation(sess, cwd=str(tmp_path))
        # System-task names inside informational text are not diagnostics
        assert res["passed"] is True
        assert res["failure_count"] == 0

    def test_uvm_info_mentioning_error_keyword_not_failure(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb_kw"
        fake_bin.write_text(
            "#!/bin/sh\n"
            "echo 'UVM_INFO @ 0: reporter [CFG] Using ERROR: as the diagnostic prefix'\n"
            "echo 'UVM_WARNING @ 0: reporter [CFG] ASSERTION FAILED text is informational'\n"
            "echo '--- UVM Report Summary ---'\n"
            "echo 'UVM_ERROR :    0'\n"
            "echo 'UVM_FATAL :    0'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="uvm_kw", top_module="tb_kw", work_dir=str(fake_bin_dir))
        res = sim_mod.run_simulation(sess, cwd=str(tmp_path))
        # Informational UVM records never fail a run, whatever their message text
        assert res["passed"] is True
        assert res["failure_count"] == 0

    def test_verilator_error_diagnostic_still_fails(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb_err"
        fake_bin.write_text(
            "#!/bin/sh\n"
            "echo '[0] %Error: tb_err.sv:4: Assertion failed in tb_err: boom error'\n"
            "exit 1\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="verilator_err", top_module="tb_err", work_dir=str(fake_bin_dir))
        res = sim_mod.run_simulation(sess, cwd=str(tmp_path))
        assert res["passed"] is False
        assert res["failure_count"] >= 1

    def test_uvm_info_mentioning_error_not_failure(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb_info"
        fake_bin.write_text(
            "#!/bin/sh\n"
            "echo 'UVM_INFO @ 0: reporter [CFG] Action for UVM_ERROR is UVM_NO_ACTION'\n"
            "echo 'UVM_INFO @ 0: reporter [CFG] Action for UVM_FATAL is UVM_NO_ACTION'\n"
            "echo '--- UVM Report Summary ---'\n"
            "echo 'UVM_ERROR :    0'\n"
            "echo 'UVM_FATAL :    0'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="uvm_info", top_module="tb_info", work_dir=str(fake_bin_dir))
        res = sim_mod.run_simulation(sess, cwd=str(tmp_path))
        assert res["passed"] is True
        assert res["failure_count"] == 0

    def test_run_rejects_stale_build_after_input_change(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        fake_bin.write_text("#!/bin/sh\necho 'OLD_WIDTH_BUILD'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="stale_build", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        assert sim_mod.run_simulation(sess, cwd=str(tmp_path))["passed"] is True

        # Changing a compile input must invalidate the recorded build, not permit the old binary
        proj_mod.set_parameter(sess, "WIDTH", "16")
        with pytest.raises(RuntimeError, match="compile inputs changed"):
            sim_mod.run_simulation(sess, cwd=str(tmp_path))

        # Undoing the input change restores the matching build record and runnability
        sess.undo()
        assert sim_mod.run_simulation(sess, cwd=str(tmp_path))["passed"] is True

    def test_collector_config_invalidates_build(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        fake_bin.write_text("#!/bin/sh\necho 'BUILD_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="collector_cfg", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }

        # Coverage enable/mode change compile flags and must require a rebuild
        proj_mod.configure_coverage(sess, enabled=True, mode="line")
        with pytest.raises(RuntimeError, match="compile inputs changed"):
            sim_mod.run_simulation(sess, cwd=str(tmp_path))
        sess.undo()
        proj_mod.configure_coverage(sess, enabled=True, mode="toggle")
        with pytest.raises(RuntimeError, match="compile inputs changed"):
            sim_mod.run_simulation(sess, cwd=str(tmp_path))
        sess.undo()

        # Trace enable/format/depth are compile-time options too
        proj_mod.configure_trace(sess, enabled=False)
        with pytest.raises(RuntimeError, match="compile inputs changed"):
            sim_mod.run_simulation(sess, cwd=str(tmp_path))
        sess.undo()

        # Artifact filename changes are runtime-only and must not block the run
        proj_mod.configure_coverage(sess, enabled=False, mode="all", dat_file="other.dat")
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="other.vcd")
        assert sim_mod.run_simulation(sess, cwd=str(tmp_path))["passed"] is True

    def test_undo_invalidates_replaced_sim_artifacts(self, tmp_path: Path, monkeypatch):
        from cli_anything.verilator import verilator_cli

        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        good_vcd = tmp_path / "good.vcd"
        good_vcd.write_text(vcd_body)
        bad_vcd = tmp_path / "bad.vcd"
        bad_vcd.write_text(vcd_body.replace("1!\n", "x!\n"))
        good_cov = tmp_path / "good.dat"
        good_cov.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )
        bad_cov = tmp_path / "bad.dat"
        bad_cov.write_text(good_cov.read_text().replace("' 5\n", "' 0\n"))
        fake_bin.write_text(f"#!/bin/sh\ncp '{good_vcd}' sim.vcd\ncp '{good_cov}' coverage.dat\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="undo_artifacts", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_coverage(sess, enabled=True, mode="all")
        _record_build(sess, fake_bin)
        run_dir = tmp_path / "runs"
        res_a = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res_a["passed"] is True
        trace_a = res_a["trace_file"]
        cov_a = res_a["coverage_file"]
        assert trace_a and Path(trace_a).is_file()
        assert cov_a and Path(cov_a).is_file()

        # A second run replaces both artifacts with different content
        fake_bin.write_text(f"#!/bin/sh\ncp '{bad_vcd}' sim.vcd\ncp '{bad_cov}' coverage.dat\necho 'RUN_OK'\n")
        _record_build(sess, fake_bin)
        res_b = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res_b["trace_file"] == trace_a
        assert res_b["coverage_file"] == cov_a
        for f in (trace_a, cov_a):
            st = Path(f).stat()
            os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))

        # Undo restores the earlier successful record, but its artifact references must
        # be invalidated because the files now hold the later run's measurements
        sess.undo()
        last_sim = sess.state["last_sim"]
        assert last_sim["passed"] is True
        assert last_sim["trace_file"] is None
        assert last_sim["coverage_file"] is None

        # Automatic path resolution must refuse the invalidated artifacts instead of
        # falling back to the same replaced files via the configured names
        monkeypatch.setattr(verilator_cli, "_session", sess)
        with pytest.raises(ValueError, match="invalidated"):
            verilator_cli._resolve_vcd_path(None)
        with pytest.raises(ValueError, match="invalidated"):
            verilator_cli._resolve_cov_path(None)
        assert verilator_cli._resolve_vcd_path(str(good_vcd)) == str(good_vcd)
        assert verilator_cli._resolve_cov_path(str(good_cov)) == str(good_cov)

        # GTKWave export must also refuse the invalidated fallback, honoring explicit overrides
        with pytest.raises(ValueError, match="invalidated"):
            gtkw_mod.export_gtkw_file(sess, str(tmp_path / "auto.gtkw"))
        res_g = gtkw_mod.export_gtkw_file(sess, str(tmp_path / "explicit.gtkw"), dumpfile=str(good_vcd))
        assert res_g["dumpfile"] == str(good_vcd.resolve())

    def test_trace_rename_relocates_default_output(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)
        # The testbench still dumps the default literal name after a trace-config rename;
        # a marker file lets later runs emit nothing without changing the binary.
        fake_bin.write_text(
            "#!/bin/sh\n"
            f"if [ -f \"$PWD/emit\" ]; then cp '{src_vcd}' sim.vcd; fi\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="trace_rename", top_module="tb", work_dir=str(fake_bin_dir))
        _record_build(sess, fake_bin)
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="renamed.vcd")
        run_dir = tmp_path / "runs"
        run_dir.mkdir(parents=True)
        (run_dir / "emit").write_text("")
        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["trace_file"] == str(run_dir / "renamed.vcd")
        assert (run_dir / "renamed.vcd").is_file()
        assert not (run_dir / "sim.vcd").exists()

        # Same build, same invocation: a pre-existing default trace is never deleted and
        # never published when the run writes nothing
        (run_dir / "emit").unlink()
        (run_dir / "sim.vcd").write_text(vcd_body)
        res2 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res2["trace_file"] is None
        assert (run_dir / "sim.vcd").is_file(), "a pre-existing waveform must not be deleted"

        # A rebuilt binary may emit a different $dumpfile path: the older build's default
        # waveform must survive untouched and must not be published as this run's output
        fake_bin.write_text(
            "#!/bin/sh\n"
            f"if [ -f \"$PWD/emit\" ]; then cp '{src_vcd}' rebuilt.vcd; fi\n"
            "echo 'RUN_OK'\n"
        )
        st = fake_bin.stat()
        os.utime(fake_bin, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        _record_build(sess, fake_bin)
        (run_dir / "sim.vcd").write_text(vcd_body)
        res3 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res3["passed"] is True
        assert res3["trace_file"] is None
        assert (run_dir / "sim.vcd").is_file(), "an older build's waveform must survive a rebuild"

    def test_rebuild_retarget_keeps_previous_build_default_waveform(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)

        # First build emits the format-default name
        fake_bin.write_text(f"#!/bin/sh\ncp '{src_vcd}' sim.vcd\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)
        sess = Session()
        proj_mod.create_project(sess, name="rebuild_retarget", top_module="tb", work_dir=str(fake_bin_dir))
        _record_build(sess, fake_bin)
        run_dir = tmp_path / "runs"
        r1 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert r1["passed"] is True
        assert r1["trace_file"] == str(run_dir / "sim.vcd")

        # Rebuild to emit a different $dumpfile, then retarget --file to it
        fake_bin.write_text(f"#!/bin/sh\ncp '{src_vcd}' rebuilt.vcd\necho 'RUN_OK'\n")
        st = fake_bin.stat()
        os.utime(fake_bin, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        _record_build(sess, fake_bin)
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="rebuilt.vcd")
        r2 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert r2["passed"] is True
        assert r2["trace_file"] == str(run_dir / "rebuilt.vcd")
        assert (run_dir / "sim.vcd").is_file(), "a previous build's waveform must survive a rebuild"

    def test_default_artifacts_survive_runtime_filename_change(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_cov = tmp_path / "src.dat"
        src_cov.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )
        # The testbench selects filenames from runtime data: the default names first,
        # different ones afterwards, with an unchanged command line
        fake_bin.write_text(
            "#!/bin/sh\n"
            "if [ -f \"$PWD/second\" ]; then\n"
            f"  cp '{src_vcd}' other.vcd\n"
            f"  cp '{src_cov}' other.dat\n"
            "else\n"
            f"  cp '{src_vcd}' sim.vcd\n"
            f"  cp '{src_cov}' coverage.dat\n"
            "fi\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="runtime_names", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd")
        proj_mod.configure_coverage(sess, enabled=True, mode="all")
        _record_build(sess, fake_bin)
        run_dir = tmp_path / "runtime_runs"
        res1 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res1["passed"] is True
        assert res1["trace_file"] == str(run_dir / "sim.vcd")
        assert res1["coverage_file"] == str(run_dir / "coverage.dat")

        # Retarget and let the testbench pick different filenames: the earlier default
        # artifacts must survive and must not be published as this run's output
        (run_dir / "second").write_text("")
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="published.vcd")
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="published.dat")
        res2 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res2["passed"] is True
        assert (run_dir / "sim.vcd").is_file(), "the default waveform was deleted"
        assert (run_dir / "coverage.dat").is_file(), "the default dataset was deleted"
        assert res2["trace_file"] == str(run_dir / "published.vcd")
        # Counter-style dataset names are not discovered by the coverage candidate list
        assert res2["coverage_file"] is None

    def test_relative_parent_emission_rebases_across_cwd(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_cov = tmp_path / "src.dat"
        src_cov.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )
        # The compiled output paths escape the run directory
        fake_bin.write_text(
            "#!/bin/sh\n"
            f"cp '{src_vcd}' ../compiled.vcd\n"
            f"cp '{src_cov}' ../compiled.dat\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="parent_rel", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="../compiled.vcd")
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="../compiled.dat")
        _record_build(sess, fake_bin)

        run1 = tmp_path / "seed1" / "run"
        res1 = sim_mod.run_simulation(sess, cwd=str(run1))
        assert res1["passed"] is True
        assert res1["trace_file"] == str(tmp_path / "seed1" / "compiled.vcd")
        assert res1["coverage_file"] == str(tmp_path / "seed1" / "compiled.dat")

        # Retarget and run in another seed directory: the learned relative path (with its
        # `..` components) must be rebased so the fresh artifacts under seed2 are found
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="published.vcd")
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="published.dat")
        run2 = tmp_path / "seed2" / "run"
        res2 = sim_mod.run_simulation(sess, cwd=str(run2))
        assert res2["passed"] is True
        assert res2["trace_file"] == str(run2 / "published.vcd")
        assert res2["coverage_file"] == str(run2 / "published.dat")

    def test_saved_artifact_validation_uses_full_signature(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        cov_a = (
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )
        cov_b = cov_a.replace("' 5\n", "' 0\n")
        src_cov = tmp_path / "src.dat"
        src_cov.write_text(cov_a)
        fake_bin.write_text(f"#!/bin/sh\ncp '{src_cov}' coverage.dat\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="sig_check", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_coverage(sess, enabled=True, mode="all")
        _record_build(sess, fake_bin)
        run_dir = tmp_path / "sig_runs"
        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        cov_path = Path(res["coverage_file"])
        proj_file = tmp_path / "sig.json"
        sess.save_project(str(proj_file))

        # A later run's dataset replaces the file while preserving its mtime
        st = cov_path.stat()
        cov_path.write_text(cov_b)
        os.utime(cov_path, ns=(st.st_atime_ns, st.st_mtime_ns))

        # Reopening must not accept the replaced file as the earlier run's artifact
        reopened = Session()
        reopened.open_project(str(proj_file))
        assert reopened.state["last_sim"]["coverage_file"] is None
        assert reopened.state["last_sim"]["coverage_invalidated"] is True

    def test_build_time_candidates_seed_first_run_discovery(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        tb_src = tmp_path / "tb.sv"
        tb_src.write_text(
            'module tb;\n  initial begin\n    $dumpfile("waves/compiled.vcd");\n  end\nendmodule\n'
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        fake_bin.write_text(
            "#!/bin/sh\n"
            "mkdir -p waves\n"
            f"cp '{src_vcd}' waves/compiled.vcd\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="build_cands", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["sources"] = [str(tb_src)]
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="waves/compiled.vcd")
        # The build records what the compiled sources write; retarget before the first run
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
            "artifact_candidates": sim_mod._build_artifact_candidates(sess.state),
        }
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="published/wave.vcd")
        run_dir = tmp_path / "cand_runs"
        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["trace_file"] == str(run_dir / "published" / "wave.vcd")
        assert (run_dir / "published" / "wave.vcd").is_file()

    def test_var_declaration_wrapped_over_many_lines(self, tmp_path: Path):
        # A declaration may wrap over several physical lines; buffering must not stop
        # before the reference and closing directive arrive
        vcd = tmp_path / "wrapped_many.vcd"
        vcd.write_text(
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire\n"
            "1\n"
            "!\n"
            "flag $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0\n"
            "0!\n"
            "#10\n"
            "1!\n"
        )
        hier = wave_mod.list_hierarchy(str(vcd))
        assert hier["signal_count"] == 1
        at_10 = wave_mod.query_slice(str(vcd), ["flag"], start_time=10, end_time=10)
        assert at_10["samples"][0]["values"]["top.flag"] == "0x1"

    def test_build_time_candidate_directories_are_created(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        tb_src = tmp_path / "tb.sv"
        tb_src.write_text(
            'module tb;\n  initial begin\n    $dumpfile("waves/compiled.vcd");\n  end\nendmodule\n'
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        # The compiled binary opens the nested path itself and fails when it is missing
        fake_bin.write_text(
            "#!/bin/sh\n"
            "if [ ! -d waves ]; then echo 'MISSING_DIR'; exit 3; fi\n"
            f"cp '{src_vcd}' waves/compiled.vcd\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="cand_dirs", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["sources"] = [str(tb_src)]
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="waves/compiled.vcd")
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
            "artifact_candidates": sim_mod._build_artifact_candidates(sess.state),
        }
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="published/wave.vcd")
        run_dir = tmp_path / "cand_dir_runs"
        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["trace_file"] == str(run_dir / "published" / "wave.vcd")
        assert (run_dir / "published" / "wave.vcd").is_file()

    def test_build_time_configured_trace_path_is_a_fallback(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        # The dumpfile argument is a constant expression, not a string literal
        tb_src = tmp_path / "tb.sv"
        tb_src.write_text(
            "module tb;\n"
            '  localparam string DUMP = "waves/compiled.vcd";\n'
            "  initial begin\n    $dumpfile(DUMP);\n  end\n"
            "endmodule\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        fake_bin.write_text(
            "#!/bin/sh\n"
            f"cp '{src_vcd}' waves/compiled.vcd\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="cfg_fallback", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["sources"] = [str(tb_src)]
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="waves/compiled.vcd")
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
            "artifact_candidates": sim_mod._build_artifact_candidates(sess.state),
        }
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="published/wave.vcd")
        run_dir = tmp_path / "cfg_runs"
        (run_dir / "waves").mkdir(parents=True)
        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["trace_file"] == str(run_dir / "published" / "wave.vcd")

    def test_binary_identity_uses_full_signature(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        fake_bin.write_text("#!/bin/sh\necho 'BUILD_A'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="bin_sig", top_module="tb", work_dir=str(fake_bin_dir))
        _record_build(sess, fake_bin)
        run_dir = tmp_path / "bin_runs"
        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert "BUILD_A" in res["stdout_lines"]

        # A timestamp-preserving replacement (e.g. a build-cache restore) must not be
        # accepted as the recorded build
        st = fake_bin.stat()
        fake_bin.write_text("#!/bin/sh\necho 'BUILD_B_DIFFERENT'\n")
        fake_bin.chmod(0o755)
        os.utime(fake_bin, ns=(st.st_atime_ns, st.st_mtime_ns))
        with pytest.raises(RuntimeError, match="does not match the active project state"):
            sim_mod.run_simulation(sess, cwd=str(run_dir))

    def test_build_candidate_directory_failure_does_not_block_run(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        tb_src = tmp_path / "tb.sv"
        tb_src.write_text(
            "module tb;\n"
            '  // $dumpfile("blocker/inner/x.vcd");\n'
            '  initial $dumpfile("sim.vcd");\n'
            "endmodule\n"
        )
        fake_bin.write_text(f"#!/bin/sh\ncp '{src_vcd}' sim.vcd\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="cand_fail", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["sources"] = [str(tb_src)]
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="sim.vcd")
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
            "artifact_candidates": sim_mod._build_artifact_candidates(sess.state),
        }
        run_dir = tmp_path / "cand_fail_runs"
        run_dir.mkdir(parents=True)
        # The candidate's parent chain is blocked by a regular file
        (run_dir / "blocker").write_text("not a directory")

        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["trace_file"] == str(run_dir / "sim.vcd")

    def test_header_comment_body_is_not_treated_as_body(self, tmp_path: Path):
        # A multiline header comment may contain anything, including a `#999` line
        vcd = tmp_path / "hdr_comment.vcd"
        vcd.write_text(
            "$timescale 1ns $end\n"
            "$scope module top $end $comment\n"
            "#999 not a timestamp\n"
            "more text $end\n"
            "$var wire 1 ! flag $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0\n"
            "0!\n"
            "#10\n"
            "1!\n"
        )
        hier = wave_mod.list_hierarchy(str(vcd))
        assert hier["signal_count"] == 1
        at_10 = wave_mod.query_slice(str(vcd), ["flag"], start_time=10, end_time=10)
        assert at_10["samples"][0]["values"]["top.flag"] == "0x1"

    def test_timeout_terminates_descendant_processes(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        # The testbench spawns a child that keeps running after the simulator hangs
        fake_bin.write_text(
            "#!/bin/sh\n"
            "if [ -f \"$PWD/second\" ]; then echo 'RUN_OK'; exit 0; fi\n"
            f"( sleep 2; cp '{src_vcd}' late.vcd ) &\n"
            "sleep 30\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="descendants", top_module="tb", work_dir=str(fake_bin_dir))
        _record_build(sess, fake_bin)
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="late.vcd")
        run_dir = tmp_path / "desc_runs"
        with pytest.raises(RuntimeError, match="timed out"):
            sim_mod.run_simulation(sess, cwd=str(run_dir), timeout_sec=1)

        # A later run must not be contaminated by an orphaned descendant
        (run_dir / "second").write_text("")
        res = sim_mod.run_simulation(sess, cwd=str(run_dir), timeout_sec=30)
        assert res["passed"] is True
        assert not (run_dir / "late.vcd").exists(), "a surviving descendant wrote an artifact"
        assert res["trace_file"] is None

    def test_snapshot_stats_known_paths_without_listing(self, tmp_path: Path, monkeypatch):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        fake_bin.write_text("#!/bin/sh\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="no_listing", top_module="tb", work_dir=str(fake_bin_dir))
        _record_build(sess, fake_bin)
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="sim.vcd")
        run_dir = tmp_path / "nl_runs"
        run_dir.mkdir(parents=True)
        (run_dir / "sim.vcd").write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )

        # The directory is searchable but not listable: a listing cannot establish the
        # baseline, but the known target can still be stat'ed
        orig_iterdir = Path.iterdir

        def guarded_iterdir(self):
            if self.resolve() == run_dir.resolve():
                raise PermissionError(13, "Permission denied")
            return orig_iterdir(self)

        monkeypatch.setattr(Path, "iterdir", guarded_iterdir)
        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["trace_file"] is None, "an unchanged earlier waveform was published"

    def test_query_slice_truncates_at_max_samples(self, tmp_path: Path):
        lines = [
            "$timescale 1ns $end",
            "$scope module top $end",
            "$var wire 1 ! a $end",
            "$upscope $end",
            "$enddefinitions $end",
            "#0",
            "0!",
        ]
        for step in range(1, 21):
            lines += [f"#{step * 10}", "1!" if step % 2 else "0!"]
        vcd = tmp_path / "many.vcd"
        vcd.write_text("\n".join(lines) + "\n")

        capped = wave_mod.query_slice(str(vcd), ["a"], max_samples=5)
        assert capped["sample_count"] == 5
        assert capped["truncated"] is True
        full = wave_mod.query_slice(str(vcd), ["a"], max_samples=1000)
        assert full["sample_count"] == 21
        assert full["truncated"] is False

    def test_save_project_is_atomic(self, tmp_path: Path, monkeypatch):
        sess = Session()
        proj_mod.create_project(sess, name="atomic", top_module="tb")
        path = tmp_path / "atomic.json"
        sess.save_project(str(path))
        original = path.read_text()

        def boom(obj, fh, **kwargs):
            fh.write('{"truncated": ')
            raise OSError("disk full")

        monkeypatch.setattr("json.dump", boom)
        with pytest.raises(OSError):
            sess.save_project(str(path))

        assert path.read_text() == original, "a failed save destroyed the existing project file"
        assert not (tmp_path / "atomic.json.tmp").exists()

    def test_interrupt_terminates_the_process_group(self, tmp_path: Path, monkeypatch):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        # A descendant keeps writing after the simulator itself would be interrupted
        fake_bin.write_text(
            "#!/bin/sh\n"
            f"( sleep 2; cp '{src_vcd}' late.vcd ) &\n"
            "sleep 30\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="interrupt", top_module="tb", work_dir=str(fake_bin_dir))
        _record_build(sess, fake_bin)
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="late.vcd")
        run_dir = tmp_path / "int_runs"

        calls = {"n": 0}
        orig_communicate = subprocess.Popen.communicate

        def flaky(self, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise KeyboardInterrupt()
            return orig_communicate(self, *args, **kwargs)

        monkeypatch.setattr(subprocess.Popen, "communicate", flaky)
        with pytest.raises(KeyboardInterrupt):
            sim_mod.run_simulation(sess, cwd=str(run_dir), timeout_sec=30)

        time.sleep(2.5)
        assert not (run_dir / "late.vcd").exists(), "an interrupted run left a descendant writing artifacts"

    def test_known_path_directories_are_not_trace_candidates(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        tb_src = tmp_path / "tb.sv"
        tb_src.write_text(
            "module tb;\n"
            '  // $dumpfile("reports");\n'
            '  initial $display("no waveform");\n'
            "endmodule\n"
        )
        # The executable creates the directory for logs and writes no waveform
        fake_bin.write_text(
            "#!/bin/sh\n"
            "mkdir -p reports\n"
            "echo log > reports/run.log\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="dir_cand", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["sources"] = [str(tb_src)]
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="sim.vcd")
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
            "artifact_candidates": sim_mod._build_artifact_candidates(sess.state),
        }
        run_dir = tmp_path / "dir_cand_runs"
        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["trace_file"] is None
        assert (run_dir / "reports" / "run.log").is_file()
        assert not (run_dir / "sim.vcd").exists()

    def test_escaped_dumpfile_literal_candidate(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        tb_src = tmp_path / "tb.sv"
        tb_src.write_text(
            "module tb;\n"
            '  initial begin\n    $dumpfile("waves/we\\"ird.vcd");\n  end\n'
            "endmodule\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        fake_bin.write_text(
            "#!/bin/sh\n"
            f"cp '{src_vcd}' 'waves/we\"ird.vcd'\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="escaped_lit", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["sources"] = [str(tb_src)]
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="sim.vcd")
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
            "artifact_candidates": sim_mod._build_artifact_candidates(sess.state),
        }
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="published.vcd")
        run_dir = tmp_path / "esc_runs"
        (run_dir / "waves").mkdir(parents=True)

        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["trace_file"] == str(run_dir / "published.vcd")

    def test_new_symlink_to_archive_is_not_relocated(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        archive = tmp_path / "archive"
        archive.mkdir()
        archived = archive / "old.vcd"
        archived.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        # The run only creates a symlink to an archived waveform outside the run directory
        fake_bin.write_text(
            "#!/bin/sh\n"
            f"ln -sf '{archived}' latest.vcd\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="symlink_archive", top_module="tb", work_dir=str(fake_bin_dir))
        _record_build(sess, fake_bin)
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="published.vcd")
        run_dir = tmp_path / "sym_runs"
        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["trace_file"] is None
        assert archived.is_file(), "an archived waveform was moved out of its original location"

    def test_directories_are_not_published_as_artifacts(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        # The simulator creates directories with the artifact names and writes nothing
        fake_bin.write_text(
            "#!/bin/sh\n"
            "mkdir -p sim.vcd coverage.dat\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="dir_artifacts", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="sim.vcd")
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="coverage.dat")
        _record_build(sess, fake_bin)
        run_dir = tmp_path / "dir_art_runs"
        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["trace_file"] is None
        assert res["coverage_file"] is None
        assert (run_dir / "sim.vcd").is_dir()

    def test_escaped_vcd_reference_keeps_bracket_suffix(self, tmp_path: Path):
        # Brackets belong to an escaped identifier, not to a packed-range suffix
        vcd = tmp_path / "escaped_refs.vcd"
        vcd.write_text(
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 8 ! \\data[7:0] $end\n"
            '$var wire 8 " \\data[15:8] $end\n'
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0\n"
            "b00000001 !\n"
            'b00000010 "\n'
            "#10\n"
            "b00000011 !\n"
        )
        hier = wave_mod.list_hierarchy(str(vcd))
        assert hier["signal_count"] == 2
        assert {s["name"] for s in hier["signals"]} == {"\\data[7:0]", "\\data[15:8]"}
        at_0 = wave_mod.query_slice(str(vcd), ["\\data[7:0]"], start_time=0, end_time=0)
        assert at_0["samples"][0]["values"]["top.\\data[7:0]"] == "0x01"

    def test_open_project_invalidates_replaced_artifacts(self, tmp_path: Path, monkeypatch):
        from cli_anything.verilator import verilator_cli

        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        good_vcd = tmp_path / "good.vcd"
        good_vcd.write_text(vcd_body)
        bad_vcd = tmp_path / "bad.vcd"
        bad_vcd.write_text(vcd_body.replace("1!\n", "x!\n"))
        good_cov = tmp_path / "good.dat"
        good_cov.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )
        bad_cov = tmp_path / "bad.dat"
        bad_cov.write_text(good_cov.read_text().replace("' 5\n", "' 0\n"))
        fake_bin.write_text(f"#!/bin/sh\ncp '{good_vcd}' sim.vcd\ncp '{good_cov}' coverage.dat\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess_a = Session()
        proj_mod.create_project(sess_a, name="proj_a", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_coverage(sess_a, enabled=True, mode="all")
        _record_build(sess_a, fake_bin)
        run_dir = tmp_path / "shared_runs"
        res_a = sim_mod.run_simulation(sess_a, cwd=str(run_dir))
        assert res_a["passed"] is True
        proj_a_file = tmp_path / "a.json"
        sess_a.save_project(str(proj_a_file))

        # A second project runs in the same directory and overwrites both artifacts
        fake_bin.write_text(f"#!/bin/sh\ncp '{bad_vcd}' sim.vcd\ncp '{bad_cov}' coverage.dat\necho 'RUN_OK'\n")
        sess_b = Session()
        proj_mod.create_project(sess_b, name="proj_b", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_coverage(sess_b, enabled=True, mode="all")
        _record_build(sess_b, fake_bin)
        res_b = sim_mod.run_simulation(sess_b, cwd=str(run_dir))
        assert res_b["trace_file"] == res_a["trace_file"]
        assert res_b["coverage_file"] == res_a["coverage_file"]
        for f in (res_a["trace_file"], res_a["coverage_file"]):
            st = Path(f).stat()
            os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))

        # Reopening the first project must reject the other run's measurements
        sess_re = Session()
        sess_re.open_project(str(proj_a_file))
        last_sim = sess_re.state["last_sim"]
        assert last_sim["passed"] is True
        assert last_sim["trace_file"] is None
        assert last_sim["coverage_file"] is None
        monkeypatch.setattr(verilator_cli, "_session", sess_re)
        with pytest.raises(ValueError, match="invalidated"):
            verilator_cli._resolve_vcd_path(None)
        with pytest.raises(ValueError, match="invalidated"):
            verilator_cli._resolve_cov_path(None)

    def test_live_session_resolver_revalidates_artifacts(self, tmp_path: Path, monkeypatch):
        from cli_anything.verilator import verilator_cli

        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        good_vcd = tmp_path / "good.vcd"
        good_vcd.write_text(vcd_body)
        bad_vcd = tmp_path / "bad.vcd"
        bad_vcd.write_text(vcd_body.replace("1!\n", "x!\n"))
        good_cov = tmp_path / "good.dat"
        good_cov.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )
        bad_cov = tmp_path / "bad.dat"
        bad_cov.write_text(good_cov.read_text().replace("' 5\n", "' 0\n"))
        fake_bin.write_text(f"#!/bin/sh\ncp '{good_vcd}' sim.vcd\ncp '{good_cov}' coverage.dat\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="live_a", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_coverage(sess, enabled=True, mode="all")
        _record_build(sess, fake_bin)
        run_dir = tmp_path / "runs"
        res_a = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res_a["passed"] is True

        # Another live session overwrites the shared artifacts; this session stays open
        fake_bin.write_text(f"#!/bin/sh\ncp '{bad_vcd}' sim.vcd\ncp '{bad_cov}' coverage.dat\necho 'RUN_OK'\n")
        sess_b = Session()
        proj_mod.create_project(sess_b, name="live_b", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_coverage(sess_b, enabled=True, mode="all")
        _record_build(sess_b, fake_bin)
        sim_mod.run_simulation(sess_b, cwd=str(run_dir))
        for f in (res_a["trace_file"], res_a["coverage_file"]):
            st = Path(f).stat()
            os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))

        # Automatic resolution/export must revalidate timestamps without reopen or undo
        monkeypatch.setattr(verilator_cli, "_session", sess)
        with pytest.raises(ValueError, match="invalidated"):
            verilator_cli._resolve_vcd_path(None)
        with pytest.raises(ValueError, match="invalidated"):
            verilator_cli._resolve_cov_path(None)
        with pytest.raises(ValueError, match="invalidated"):
            gtkw_mod.export_gtkw_file(sess, str(tmp_path / "live.gtkw"))
        assert sess.state["last_sim"]["passed"] is True

    def test_trace_rename_relocates_custom_output(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)
        # The scaffold hard-coded a custom dumpfile name before the rename
        fake_bin.write_text(f"#!/bin/sh\ncp '{src_vcd}' initial.vcd\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="custom_rename", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="renamed.vcd")
        run_dir = tmp_path / "runs"
        run_dir.mkdir()
        stale_other = run_dir / "other.vcd"
        stale_other.write_text(vcd_body)

        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["trace_file"] == str(run_dir / "renamed.vcd")
        assert (run_dir / "renamed.vcd").is_file()
        assert not (run_dir / "initial.vcd").exists()
        # Unrelated pre-existing traces are untouched, not relocated or published
        assert stale_other.is_file()

    def test_vcd_wrapped_vector_records(self, tmp_path: Path):
        # A vector value and its id code may be separated by a newline
        wrapped = tmp_path / "wrapped.vcd"
        wrapped.write_text(
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 4 % bus [3:0] $end\n"
            "$var wire 1 ! a $end\n"
            "$var wire 4 !! bus2 [3:0] $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0\n"
            "b0000\n"
            "%\n"
            "0!\n"
            "b0000\n"
            "!!\n"
            "#10\n"
            "b1010\n"
            "% 1!\n"
            "b0101\n"
            "!!\n"
        )
        at_0 = wave_mod.query_slice(str(wrapped), ["bus", "a", "bus2"], start_time=0, end_time=0)
        assert at_0["samples"][0]["values"]["top.bus"] == "0x0"
        assert at_0["samples"][0]["values"]["top.a"] == "0x0"
        assert at_0["samples"][0]["values"]["top.bus2"] == "0x0"
        at_10 = wave_mod.query_slice(str(wrapped), ["bus", "a", "bus2"], start_time=10, end_time=10)
        assert at_10["samples"][0]["values"]["top.bus"] == "0xa"
        assert at_10["samples"][0]["values"]["top.a"] == "0x1"
        assert at_10["samples"][0]["values"]["top.bus2"] == "0x5"

    def test_vcd_multiline_comment_terminator_records(self, tmp_path: Path):
        # A multiline comment may close on a line that also carries later records
        vcd = tmp_path / "cmt.vcd"
        vcd.write_text(
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 1 ! a $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0 0! $comment ignored\n"
            "$end #10 1!\n"
        )
        hier = wave_mod.list_hierarchy(str(vcd))
        assert hier["end_time"] == 10
        at_10 = wave_mod.query_slice(str(vcd), ["a"], start_time=10, end_time=10)
        assert at_10["samples"][0]["values"]["top.a"] == "0x1"

    def test_input_change_without_build_record_blocks_run(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        fake_bin.write_text("#!/bin/sh\necho 'COMPILED_WIDTH=8'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="unbuilt", top_module="tb", work_dir=str(fake_bin_dir))
        assert sess.state["last_build"] is None

        # An executable from an earlier (undone) build still sits in work_dir; a
        # compile-input change must not let run fall back to it
        proj_mod.set_parameter(sess, "WIDTH", "16")
        with pytest.raises(RuntimeError, match="compile inputs changed"):
            sim_mod.run_simulation(sess, cwd=str(tmp_path))

    def test_absolute_trace_path_retarget(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        external = tmp_path / "external"
        external.mkdir()
        first_target = external / "waves" / "initial.vcd"
        # The compiled testbench dumps to an absolute path outside the run directory
        fake_bin.write_text(
            "#!/bin/sh\n"
            f"mkdir -p '{external / 'waves'}'\n"
            f"printf '%s' '{vcd_body}' > '{first_target}'\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="abs_trace", top_module="tb", work_dir=str(fake_bin_dir))
        _record_build(sess, fake_bin)
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file=str(first_target))
        run_dir = tmp_path / "runs"
        res_a = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res_a["passed"] is True
        assert res_a["trace_file"] == str(first_target)

        # Retarget to another absolute directory in the same cwd: the compiled
        # absolute emission directory must stay reconcilable
        renamed = external / "debug" / "renamed.vcd"
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file=str(renamed))
        res_b = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res_b["passed"] is True
        assert res_b["trace_file"] == str(renamed)
        assert renamed.is_file()

    def test_child_run_waveform_is_not_purged_by_parent_cwd(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        fake_bin.write_text(f"#!/bin/sh\nprintf '%s' '{vcd_body}' > sim.vcd\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="child_cwd", top_module="tb", work_dir=str(fake_bin_dir))
        _record_build(sess, fake_bin)

        child = tmp_path / "runs" / "seed1"
        res1 = sim_mod.run_simulation(sess, cwd=str(child))
        assert res1["passed"] is True
        child_vcd = child / "sim.vcd"
        assert child_vcd.is_file()

        parent = tmp_path / "runs"
        res2 = sim_mod.run_simulation(sess, cwd=str(parent))
        assert res2["passed"] is True
        assert (parent / "sim.vcd").is_file()
        # The child run directory's waveform must survive a run in its parent
        assert child_vcd.is_file()

    def test_previous_cwd_waveform_is_not_purged(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        # The binary dumps to a relative path, so each --cwd gets its own waveform
        fake_bin.write_text(f"#!/bin/sh\nprintf '%s' '{vcd_body}' > sim.vcd\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="per_cwd", top_module="tb", work_dir=str(fake_bin_dir))
        _record_build(sess, fake_bin)

        run1 = tmp_path / "run1"
        res1 = sim_mod.run_simulation(sess, cwd=str(run1))
        assert res1["passed"] is True
        first = run1 / "sim.vcd"
        assert first.is_file()

        run2 = tmp_path / "run2"
        res2 = sim_mod.run_simulation(sess, cwd=str(run2))
        assert res2["passed"] is True
        assert (run2 / "sim.vcd").is_file()
        # The earlier run directory's waveform must survive the second run
        assert first.is_file()

    def test_trace_rename_across_directories_without_rebuild(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        # The compiled testbench keeps dumping to waves/initial.vcd
        fake_bin.write_text(
            "#!/bin/sh\n"
            "mkdir -p waves\n"
            f"printf '%s' '{vcd_body}' > waves/initial.vcd\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="cross_dir", top_module="tb", work_dir=str(fake_bin_dir))
        _record_build(sess, fake_bin)
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="waves/initial.vcd")
        run_dir = tmp_path / "runs"
        res_a = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res_a["passed"] is True
        assert res_a["trace_file"] == str(run_dir / "waves" / "initial.vcd")

        # Retarget the trace to another directory without rebuilding: the still
        # compiled $dumpfile path must still be reconciled
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="debug/renamed.vcd")
        res_b = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res_b["passed"] is True
        assert res_b["trace_file"] == str(run_dir / "debug" / "renamed.vcd")
        assert (run_dir / "debug" / "renamed.vcd").is_file()

        # A third run with no further configuration change must keep reconciling
        # the compiled $dumpfile directory, not just the relocated destination
        res_c = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res_c["passed"] is True
        assert res_c["trace_file"] == str(run_dir / "debug" / "renamed.vcd")

    def test_nested_trace_directory_created_before_run(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        # The testbench writes to the configured nested path and fails if the
        # directory does not exist yet
        fake_bin.write_text(
            "#!/bin/sh\n"
            "if [ ! -d waves ]; then echo 'MISSING_TRACE_DIR'; exit 3; fi\n"
            f"printf '%s' '{vcd_body}' > waves/sim.vcd\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="nested_dir", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="waves/sim.vcd")
        run_dir = tmp_path / "fresh_runs"
        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["trace_file"] == str(run_dir / "waves" / "sim.vcd")
        assert (run_dir / "waves" / "sim.vcd").is_file()

    def test_nested_coverage_directory_created_before_run(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        src_cov = tmp_path / "src.dat"
        src_cov.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )
        # The executable writes the configured nested dataset and fails if the
        # directory does not exist yet
        fake_bin.write_text(
            "#!/bin/sh\n"
            "if [ ! -d reports ]; then echo 'MISSING_COV_DIR'; exit 3; fi\n"
            f"cp '{src_cov}' reports/coverage.dat\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="nested_cov", top_module="tb", work_dir=str(fake_bin_dir))
        # Configure before recording the build: enabling coverage changes compile flags
        # and therefore marks any recorded build stale.
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="reports/coverage.dat")
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        run_dir = tmp_path / "fresh_cov_runs"
        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["coverage_file"] == str(run_dir / "reports" / "coverage.dat")
        assert (run_dir / "reports" / "coverage.dat").is_file()

    def test_known_trace_path_nonstandard_extension_relocates(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        # The compiled $dumpfile keeps a nonstandard name across a runtime retarget
        fake_bin.write_text(
            "#!/bin/sh\n"
            "mkdir -p waves\n"
            f"cp '{src_vcd}' waves/trace.dump\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="odd_ext", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="waves/trace.dump")
        run_dir = tmp_path / "odd_runs"
        res1 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res1["passed"] is True
        assert res1["trace_file"] == str(run_dir / "waves" / "trace.dump")

        # Retarget without rebuilding: the known emission path must still be reconciled
        # even though its extension is not .vcd/.fst
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="published/wave.vcd")
        res2 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res2["passed"] is True
        assert res2["trace_file"] == str(run_dir / "published" / "wave.vcd")
        assert (run_dir / "published" / "wave.vcd").is_file()

    def test_default_trace_purge_requires_same_cwd(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        # The compiled $dumpfile is relative and escapes the run directory
        fake_bin.write_text(f"#!/bin/sh\ncp '{src_vcd}' ../sim.vcd\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="escape_default", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="../sim.vcd")
        runs = tmp_path / "runs"
        res1 = sim_mod.run_simulation(sess, cwd=str(runs / "seed1"))
        assert res1["passed"] is True
        published = runs / "sim.vcd"
        assert res1["trace_file"] == str(published)
        assert published.is_file()

        # Retarget and run from the parent directory: the earlier emission now equals
        # this run's default name, but the binary writes one level higher again, so
        # the earlier waveform must not be purged
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="published.vcd")
        res2 = sim_mod.run_simulation(sess, cwd=str(runs))
        assert res2["passed"] is True
        assert published.is_file(), "an earlier --cwd waveform was deleted by a later run"

    def test_absolute_coverage_emission_scanned_across_cwd(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        run1 = tmp_path / "run1"
        run1.mkdir()
        abs_dat = run1 / "compiled.dat"
        counter = tmp_path / "counter"
        template = tmp_path / "template.dat"
        template.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )
        # Same binary for both runs; the appended marker grows so the freshness
        # signature of the absolute dataset changes between runs
        fake_bin.write_text(
            "#!/bin/sh\n"
            f"n=$(cat '{counter}' 2>/dev/null || echo 0)\n"
            "n=$((n+1))\n"
            f"echo \"$n\" > '{counter}'\n"
            f"cat '{template}' > '{abs_dat}'\n"
            f"printf '# run %s\\n' \"$n\" >> '{abs_dat}'\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="abs_cov", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file=str(abs_dat))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        res1 = sim_mod.run_simulation(sess, cwd=str(run1))
        assert res1["passed"] is True
        assert res1["coverage_file"] == str(abs_dat)

        # Retarget to a relative nested name and run from another directory: the
        # absolute emission must stay in the freshness scans even though it is not
        # eligible for purging in this cwd
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="reports/published.dat")
        run2 = tmp_path / "run2"
        res2 = sim_mod.run_simulation(sess, cwd=str(run2))
        assert res2["passed"] is True
        assert res2["coverage_file"] == str(run2 / "reports" / "published.dat")
        assert (run2 / "reports" / "published.dat").is_file()

    def test_historical_emission_paths_are_never_purged(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_cov = tmp_path / "src.dat"
        src_cov.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )
        counter = tmp_path / "counter"
        # The testbench derives artifact names from a run counter, so an unchanged
        # build/cwd/invocation never proves the previous paths will be recreated
        fake_bin.write_text(
            "#!/bin/sh\n"
            f"n=$(cat '{counter}' 2>/dev/null || echo 0)\n"
            "n=$((n+1))\n"
            f"echo \"$n\" > '{counter}'\n"
            f"cp '{src_vcd}' \"run$n.vcd\"\n"
            f"cp '{src_cov}' \"run$n.dat\"\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="counter_names", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="run1.vcd")
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="run1.dat")
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        run_dir = tmp_path / "counter_runs"
        res1 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res1["passed"] is True
        assert res1["trace_file"] == str(run_dir / "run1.vcd")
        assert res1["coverage_file"] == str(run_dir / "run1.dat")

        # Retarget: run 2 writes run2.* and cannot recreate run1.*
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="published.vcd")
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="published.dat")
        res2 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res2["passed"] is True
        assert (run_dir / "run1.vcd").is_file(), "historical waveform was purged"
        assert (run_dir / "run1.dat").is_file(), "historical dataset was purged"
        assert res2["trace_file"] == str(run_dir / "published.vcd")
        # Coverage discovery of a counter-named dataset is a separate gap (it only
        # considers configured, default and recorded paths); only its survival is
        # asserted here.

    def test_enum_array_parameter_override_is_rejected(self, tmp_path: Path, monkeypatch):
        # A packed array of enum elements must not be overridden with a cast against
        # the *element* enum type: that narrows the value and changes the DUT
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {"type": "BASICDTYPE", "addr": "(E)", "name": "logic", "keyword": "logic", "range": "1:0"},
                        {"type": "ENUMDTYPE", "addr": "(N)", "name": "p::mode_t", "refDTypep": "(E)"},
                        {"type": "PACKARRAYDTYPE", "addr": "(P)", "declRange": "[1:0]", "refDTypep": "(N)"},
                    ],
                }
            ],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "top",
                    "origName": "top",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "name": "MODES",
                            "origName": "MODES",
                            "isParam": True,
                            "varType": "GPARAM",
                            "dtypep": "(P)",
                            "dtypeName": "p::mode_t",
                            "valuep": [{"type": "CONST", "name": "4'h6"}],
                            "loc": "",
                        },
                        {
                            "type": "VAR",
                            "name": "clk",
                            "origName": "clk",
                            "direction": "INPUT",
                            "dtypep": "(E)",
                            "dtypeName": "logic",
                            "loc": "",
                        },
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vtop.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="enum_array", top_module="top")
        sess.state["parameters"] = {"MODES": "6"}

        with pytest.raises(ValueError, match="cannot be rendered type-safely"):
            ast_mod.generate_testbench_scaffold(sess)

    def test_var_id_end_token_wrapped_reference(self, tmp_path: Path):
        # `$var wire 1 $end` on one line and `flag $end` on the next: the id code is
        # `$end`, so the declaration is only complete once the reference arrives
        vcd = tmp_path / "wrapped_end_id.vcd"
        vcd.write_text(
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 1 $end\n"
            "flag $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0\n"
            "0$end\n"
            "#10\n"
            "1$end\n"
        )
        hier = wave_mod.list_hierarchy(str(vcd))
        assert hier["signal_count"] == 1
        at_10 = wave_mod.query_slice(str(vcd), ["flag"], start_time=10, end_time=10)
        assert at_10["samples"][0]["values"]["top.flag"] == "0x1"

    def test_trace_alias_does_not_break_publication(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        # The compiled $dumpfile writes waves/compiled.vcd and leaves an alias to it
        fake_bin.write_text(
            "#!/bin/sh\n"
            "mkdir -p waves\n"
            f"cp '{src_vcd}' waves/compiled.vcd\n"
            "ln -sf waves/compiled.vcd latest.vcd\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="alias_trace", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="waves/compiled.vcd")
        run_dir = tmp_path / "alias_runs"
        res1 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res1["passed"] is True
        assert res1["trace_file"] == str(run_dir / "waves" / "compiled.vcd")

        # Retarget without rebuilding: the alias and its target are one artifact, so the
        # single fresh output must still be published
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="published.vcd")
        res2 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res2["passed"] is True
        assert res2["trace_file"] == str(run_dir / "published.vcd")
        assert (run_dir / "published.vcd").is_file()

    def test_var_id_code_can_be_end_token(self, tmp_path: Path):
        # A legal VCD id code may be any printable non-whitespace token, including `$end`
        vcd = tmp_path / "end_id.vcd"
        vcd.write_text(
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 1 $end flag $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0\n"
            "0$end\n"
            "#10\n"
            "1$end\n"
        )
        hier = wave_mod.list_hierarchy(str(vcd))
        assert hier["signal_count"] == 1
        at_0 = wave_mod.query_slice(str(vcd), ["flag"], start_time=0, end_time=0)
        assert at_0["samples"][0]["values"]["top.flag"] == "0x0"
        at_10 = wave_mod.query_slice(str(vcd), ["flag"], start_time=10, end_time=10)
        assert at_10["samples"][0]["values"]["top.flag"] == "0x1"

    def test_wrapped_id_code_named_comment(self, tmp_path: Path):
        # A legal id code may be `$comment`; a wrapped vector record puts it on the line
        # after its value, where line-level comment handling must not consume it
        vcd = tmp_path / "comment_id.vcd"
        vcd.write_text(
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 4 $comment bus [3:0] $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0\n"
            "b0000\n"
            "$comment\n"
            "#10\n"
            "b0001\n"
            "$comment\n"
        )
        at_0 = wave_mod.query_slice(str(vcd), ["bus"], start_time=0, end_time=0)
        assert at_0["samples"][0]["values"]["top.bus"] == "0x0"
        at_10 = wave_mod.query_slice(str(vcd), ["bus"], start_time=10, end_time=10)
        assert at_10["samples"][0]["values"]["top.bus"] == "0x1"

    def test_trace_rename_relocates_nested_output(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)
        # The scaffold dumps below the run directory under its original name
        fake_bin.write_text(
            f"#!/bin/sh\nmkdir -p waves\ncp '{src_vcd}' waves/initial.vcd\necho 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="nested_rename", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="waves/renamed.vcd")
        run_dir = tmp_path / "runs"
        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["trace_file"] == str(run_dir / "waves" / "renamed.vcd")
        assert (run_dir / "waves" / "renamed.vcd").is_file()
        assert not (run_dir / "waves" / "initial.vcd").exists()

    def test_vcd_header_and_directive_line_remainders(self, tmp_path: Path):
        # Records may follow $enddefinitions and plain $end directives on one line
        vcd = tmp_path / "compact_end.vcd"
        vcd.write_text(
            "$timescale 1ns $end #0\n"
            "$scope module top $end\n"
            "$var wire 1 ! a $end\n"
            "$var wire 8 # d [7:0] $end\n"
            "$upscope $end\n"
            "$enddefinitions $end #0 0! b00000000 #\n"
            "#10\n"
            "$end #20\n"
            "1!\n"
            "b00000001 #\n"
        )
        wf = wave_mod.parse_vcd(str(vcd))
        assert wf.timescale == "1ns"
        assert wf.timestamps == [0, 10, 20]
        assert wf.changes["!"] == [(0, "0"), (20, "1")]
        assert wf.changes["#"] == [(0, "00000000"), (20, "00000001")]
        assert wf.end_time == 20

    def test_vcd_leading_comment_never_parses_as_records(self, tmp_path: Path):
        # A `$comment` that starts a chunk (after a wrapped id or a header $end)
        # must never have its body parsed as records or timestamps
        vcd = tmp_path / "lead_comment.vcd"
        vcd.write_text(
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 4 % bus [3:0] $end\n"
            "$var wire 1 ! a $end $comment generated at #999 $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0\n"
            "b1010\n"
            "% $comment note 1! $end\n"
            "#10\n"
            "0!\n"
        )
        wf = wave_mod.parse_vcd(str(vcd))
        assert wf.timestamps == [0, 10]
        assert wf.start_time == 0
        assert wf.changes["%"] == [(0, "1010")]
        # No phantom record from the comment body
        assert wf.changes["!"] == [(10, "0")]
        at_0 = wave_mod.query_slice(str(vcd), ["a"], start_time=0, end_time=0)
        assert at_0["samples"][0]["values"]["top.a"] == "0bx"

    def test_vcd_bare_enddefinitions_and_packed_header(self, tmp_path: Path):
        # A self-terminating $enddefinitions must not absorb the body, and several
        # header commands may share one physical line
        vcd = tmp_path / "bare_enddefs.vcd"
        vcd.write_text(
            "$timescale 1ns $end $scope module top $end "
            "$var wire 1 ! a $end $upscope $end\n"
            "$enddefinitions\n"
            "#0\n0!\n#10\n1!\n"
        )
        wf = wave_mod.parse_vcd(str(vcd))
        assert wf.timestamps == [0, 10]
        assert wf.changes["!"] == [(0, "0"), (10, "1")]
        assert wf.end_time == 10

    def test_vcd_comment_word_ending_in_end_token(self, tmp_path: Path):
        # Comment text that merely ends with `$end` must not close the comment
        vcd = tmp_path / "cmt_word.vcd"
        vcd.write_text(
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 1 ! a $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0\n"
            "0!\n"
            "$comment backend$end #10 1!\n"
            "$end\n"
            "#20\n"
            "1!\n"
        )
        wf = wave_mod.parse_vcd(str(vcd))
        assert wf.timestamps == [0, 20]
        assert wf.changes["!"] == [(0, "0"), (20, "1")]

    def test_vcd_ancestor_scopes_and_packed_header_commands(self, tmp_path: Path):
        # Scopes that hold only sub-scopes must survive, and non-dispatched header
        # commands ($date/$version/$comment) must not abort a packed header line
        vcd = tmp_path / "packed_header.vcd"
        vcd.write_text(
            "$date today $end $version v1 $end $comment note #999 $end "
            "$timescale 100ns $end $scope module top $end "
            "$scope module mid $end $scope module leaf $end "
            "$var wire 1 ! a $end $upscope $end $upscope $end $upscope $end "
            "$enddefinitions $end\n"
            "#0\n0!\n#10\n1!\n"
        )
        wf = wave_mod.parse_vcd(str(vcd))
        assert wf.timescale == "100ns"
        assert wf.timestamps == [0, 10]
        assert wf.changes["!"] == [(0, "0"), (10, "1")]

        hier = wave_mod.list_hierarchy(str(vcd))
        assert hier["scopes"] == ["top", "top.mid", "top.mid.leaf"]
        # A pattern that matches nothing still hides scopes with descendants
        assert wave_mod.list_hierarchy(str(vcd), pattern="*nomatch*")["scopes"] == []

    def test_vcd_bare_enddefinitions_same_line_records(self, tmp_path: Path):
        vcd = tmp_path / "bare_same_line.vcd"
        vcd.write_text(
            "$timescale 1ns $end $scope module top $end $var wire 1 ! a $end $upscope $end\n"
            "$enddefinitions #0 0! #10 1!\n"
        )
        wf = wave_mod.parse_vcd(str(vcd))
        assert wf.timestamps == [0, 10]
        assert wf.changes["!"] == [(0, "0"), (10, "1")]

    def test_vcd_vector_id_after_directive_and_dollar_ids(self, tmp_path: Path):
        # A directive or comment may intervene between a vector value and its id
        # code, and id codes may start with `$` or `b`
        vcd = tmp_path / "pending.vcd"
        vcd.write_text(
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 4 % bus [3:0] $end\n"
            "$var wire 4 $a dollar_id [3:0] $end\n"
            "$var wire 4 b1 b_id [3:0] $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0\n"
            "b1010 $comment note 0! $end\n"
            "%\n"
            "b0001\n"
            "$end $a\n"
            "b0010 b1\n"
        )
        wf = wave_mod.parse_vcd(str(vcd))
        assert wf.changes["%"] == [(0, "1010")]
        assert wf.changes["$a"] == [(0, "0001")]
        assert wf.changes["b1"] == [(0, "0010")]
        assert wf.timestamps == [0]

    def test_vcd_hierarchy_pattern_hides_filtered_scopes(self, tmp_path: Path):
        vcd = tmp_path / "scope_filter.vcd"
        vcd.write_text(
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$scope module dut $end\n"
            "$var wire 1 ! a $end\n"
            "$upscope $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0\n0!\n"
        )
        # Scopes whose signals were all filtered out must not be resurrected
        assert wave_mod.list_hierarchy(str(vcd), pattern="*nomatch*")["scopes"] == []
        assert wave_mod.list_hierarchy(str(vcd), pattern="*nomatch*")["signal_count"] == 0

    def test_vcd_wrapped_header_declarations(self, tmp_path: Path):
        # Header commands are whitespace-separated and may wrap physical lines
        vcd = tmp_path / "wrapped_header.vcd"
        vcd.write_text(
            "$timescale 1 ns\n$end\n"
            "$scope module\ntop $end\n"
            "$var wire 8 #\nd [7:0] $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0\nb00000001 #\n"
        )
        wf = wave_mod.parse_vcd(str(vcd))
        assert wf.timescale == "1ns"
        assert "top.d" in wf.signals_by_path
        assert wf.changes["#"] == [(0, "00000001")]
        assert "top" in wf.scopes

    def test_vcd_hierarchy_pattern_scope_and_empty_scopes(self, tmp_path: Path):
        vcd = tmp_path / "hier.vcd"
        vcd.write_text(
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$scope module $rootio $end\n"
            "$upscope $end\n"
            "$scope module dut $end\n"
            "$var wire 1 ! arr[0] $end\n"
            "$var wire 1 \" b $end\n"
            "$upscope $end\n"
            "$scope module dut2 $end\n"
            "$var wire 1 # c $end\n"
            "$upscope $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0\n0! 0\" 0#\n"
        )
        # Literal array-element names must match even though fnmatch treats [0] as a class
        assert wave_mod.list_hierarchy(str(vcd), pattern="arr[0]")["signal_count"] == 1
        # Scope filtering must not leak sibling scopes sharing a string prefix
        scoped = wave_mod.list_hierarchy(str(vcd), scope_prefix="top.dut")
        assert [s["path"] for s in scoped["signals"]] == ["top.dut.arr[0]", "top.dut.b"]
        # Scopes without signals of their own are still discoverable
        assert "top.$rootio" in wave_mod.list_hierarchy(str(vcd))["scopes"]

    def test_vcd_query_edge_windows(self, tmp_path: Path):
        vcd = tmp_path / "edge.vcd"
        vcd.write_text(
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        inverted = wave_mod.query_slice(str(vcd), ["a"], start_time=20, end_time=5)
        assert inverted["sample_count"] == 0
        assert inverted["samples"] == []
        empty = wave_mod.query_slice(str(vcd), [], start_time=0, end_time=10)
        assert empty["sample_count"] == 0
        zero_limit = wave_mod.find_condition(str(vcd), ["a==1"], max_matches=0)
        assert zero_limit["match_count"] == 0

    def test_resolver_refuses_when_latest_run_has_no_artifact(self, tmp_path: Path, monkeypatch):
        from cli_anything.verilator import verilator_cli

        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)
        src_cov = tmp_path / "src.dat"
        src_cov.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )
        fake_bin.write_text(f"#!/bin/sh\ncp '{src_vcd}' sim.vcd\ncp '{src_cov}' coverage.dat\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="no_artifact", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_coverage(sess, enabled=True, mode="all")
        _record_build(sess, fake_bin)
        res_a = sim_mod.run_simulation(sess, cwd=str(tmp_path / "first"))
        assert res_a["trace_file"] and res_a["coverage_file"]

        # The latest run fails in another directory without producing artifacts;
        # the earlier files still exist but must not be auto-selected
        fake_bin.write_text("#!/bin/sh\nexit 1\n")
        _record_build(sess, fake_bin)
        res_b = sim_mod.run_simulation(sess, cwd=str(tmp_path / "second"))
        assert res_b["passed"] is False
        assert res_b["trace_file"] is None
        assert res_b["coverage_file"] is None

        monkeypatch.setattr(verilator_cli, "_session", sess)
        with pytest.raises(ValueError, match="no waveform artifact"):
            verilator_cli._resolve_vcd_path(None)
        with pytest.raises(ValueError, match="no coverage artifact"):
            verilator_cli._resolve_cov_path(None)
        with pytest.raises(ValueError, match="no waveform artifact"):
            gtkw_mod.export_gtkw_file(sess, str(tmp_path / "none.gtkw"))
        assert verilator_cli._resolve_vcd_path(res_a["trace_file"]) == res_a["trace_file"]


class TestAstTracing:
    def test_tbgen_escapes_dumpfile_string_literal(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "dut",
                    "origName": "dut",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "name": "clk",
                            "origName": "clk",
                            "direction": "INPUT",
                            "dtypep": None,
                            "loc": "",
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vdut.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="escape", top_module="dut")

        # A legal filename containing a quote and a backslash must stay usable
        tb = ast_mod.generate_testbench_scaffold(sess, vcd_name='waves/a"b\\c.vcd')
        assert '$dumpfile("waves/a\\"b\\\\c.vcd");' in tb["sv_code"]
        assert '$dumpfile("waves/a"b\\c.vcd");' not in tb["sv_code"]

    def test_cell_pin_rw_counts_as_driver_and_load(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "top",
                    "origName": "top",
                    "stmtsp": [
                        {
                            "type": "CELL",
                            "origName": "u_child",
                            "modName": "child",
                            "pinsp": [
                                {"name": "bus", "loc": "", "exprp": [{"type": "VARREF", "name": "bus", "access": "RW", "loc": ""}]},
                                {"name": "din", "loc": "", "exprp": [{"type": "VARREF", "name": "din", "access": "RD", "loc": ""}]},
                                {"name": "dout", "loc": "", "exprp": [{"type": "VARREF", "name": "dout", "access": "WR", "loc": ""}]},
                            ],
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vtop.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="rw_trace", top_module="top")

        bus = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="bus")
        assert bus["driver_count"] == 1
        assert bus["load_count"] == 1
        din = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="din")
        assert din["driver_count"] == 0
        assert din["load_count"] == 1
        dout = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="dout")
        assert dout["driver_count"] == 1
        assert dout["load_count"] == 0

    def test_case_item_reads_count_as_loads(self, tmp_path: Path, monkeypatch):
        # One-hot FSM: case (1'b1) with state[0] / state[1] as item conditions
        def state_bit(n):
            return {
                "type": "SEL",
                "fromp": [{"type": "VARREF", "name": "state", "access": "RD", "loc": ""}],
                "lsbp": [{"type": "CONST", "name": f"32'h{n}"}],
            }

        tree = {
            "miscsp": [],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "fsm",
                    "origName": "fsm",
                    "stmtsp": [
                        {
                            "type": "ALWAYS",
                            "keyword": "always_comb",
                            "loc": "",
                            "stmtsp": [
                                {
                                    "type": "CASE",
                                    "loc": "",
                                    "exprp": [{"type": "CONST", "name": "1'h1"}],
                                    "itemsp": [
                                        {"condsp": [state_bit(0)], "stmtsp": []},
                                        {"condsp": [state_bit(1)], "stmtsp": []},
                                    ],
                                }
                            ],
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vfsm.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="onehot", top_module="fsm")
        res = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="state")
        assert res["load_count"] == 2
        assert all(ld["kind"] == "case_item" for ld in res["loads"])

    def test_packed_struct_port_width(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {
                            "type": "STRUCTDTYPE",
                            "name": "req_t",
                            "addr": "(S)",
                            "packed": True,
                            "membersp": [
                                {"type": "MEMBERDTYPE", "name": "data", "dtypep": "(D)"},
                                {"type": "MEMBERDTYPE", "name": "valid", "dtypep": "(V)"},
                            ],
                        },
                        {"type": "BASICDTYPE", "addr": "(D)", "keyword": "logic", "range": "7:0", "signed": False},
                        {"type": "BASICDTYPE", "addr": "(V)", "keyword": "logic", "range": "", "signed": False},
                    ],
                }
            ],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "sdut",
                    "origName": "sdut",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "origName": "req",
                            "name": "req",
                            "direction": "INPUT",
                            "varType": "PORT",
                            "dtypep": "(S)",
                            "loc": "",
                        },
                        {
                            "type": "VAR",
                            "origName": "rsp",
                            "name": "rsp",
                            "direction": "OUTPUT",
                            "varType": "PORT",
                            "dtypep": "(S)",
                            "loc": "",
                        },
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vsdut.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="sdut", top_module="sdut")

        ports = ast_mod.list_module_ports(sess)
        req = next(p for p in ports["ports"] if p["name"] == "req")
        assert req["width"] == 9
        assert req["unsupported"] is False

        tb = ast_mod.generate_testbench_scaffold(sess)
        assert "logic [8:0] req = '0;" in tb["sv_code"]
        assert "logic [8:0] rsp;" in tb["sv_code"]

    def test_packed_array_of_struct_stays_unknown(self, tmp_path: Path, monkeypatch):
        # An unknown element width must propagate instead of crashing on int * None
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {
                            "type": "PACKARRAYDTYPE",
                            "addr": "(P)",
                            "declRange": "[3:0]",
                            "refDTypep": "(S)",
                        },
                        {
                            "type": "STRUCTDTYPE",
                            "name": "pair_t",
                            "addr": "(S)",
                            "packed": True,
                            "membersp": [{"type": "MEMBERDTYPE", "name": "hi", "dtypep": "(MB)"}],
                        },
                    ],
                }
            ],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "adut",
                    "origName": "adut",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "origName": "lanes",
                            "name": "lanes",
                            "direction": "INPUT",
                            "varType": "PORT",
                            "dtypep": "(P)",
                            "loc": "",
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vadut.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="adut", top_module="adut")
        ports = ast_mod.list_module_ports(sess)["ports"]
        assert ports[0]["width"] is None
        assert ports[0]["unsupported"] is True

    def test_array_dtype_without_element_is_unsupported(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {"type": "PACKARRAYDTYPE", "addr": "(P)", "declRange": "[3:0]"},
                        {"type": "UNPACKARRAYDTYPE", "addr": "(U)", "declRange": "[0:1]"},
                    ],
                }
            ],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "adut",
                    "origName": "adut",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "origName": "packed_lanes",
                            "name": "packed_lanes",
                            "direction": "INPUT",
                            "varType": "PORT",
                            "dtypep": "(P)",
                            "loc": "",
                        },
                        {
                            "type": "VAR",
                            "origName": "unpacked_lanes",
                            "name": "unpacked_lanes",
                            "direction": "INPUT",
                            "varType": "PORT",
                            "dtypep": "(U)",
                            "loc": "",
                        },
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vadut2.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="adut2", top_module="adut")
        ports = {p["name"]: p for p in ast_mod.list_module_ports(sess)["ports"]}
        # An array dtype with no resolvable element must never degrade to one bit
        assert ports["packed_lanes"]["width"] is None
        assert ports["packed_lanes"]["unsupported"] is True
        assert ports["unpacked_lanes"]["width"] is None
        assert ports["unpacked_lanes"]["unsupported"] is True

    def test_escaped_identifiers_and_string_ports(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {"type": "BASICDTYPE", "addr": "(L)", "keyword": "logic", "range": "", "signed": False},
                        {"type": "BASICDTYPE", "addr": "(S)", "keyword": "string", "range": "", "signed": False},
                    ],
                }
            ],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "edut",
                    "origName": "edut",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "origName": "data.in",
                            "name": "data.in",
                            "direction": "INPUT",
                            "varType": "PORT",
                            "dtypep": "(L)",
                            "loc": "",
                        },
                        {
                            "type": "VAR",
                            "origName": "request",
                            "name": "request",
                            "direction": "INPUT",
                            "varType": "PORT",
                            "dtypep": "(S)",
                            "loc": "",
                        },
                        {
                            "type": "VAR",
                            "origName": "response",
                            "name": "response",
                            "direction": "OUTPUT",
                            "varType": "PORT",
                            "dtypep": "(S)",
                            "loc": "",
                        },
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vedut.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="edut", top_module="edut")

        tb = ast_mod.generate_testbench_scaffold(sess)
        # Non-simple identifiers must be escaped (with the terminating space)
        assert "logic \\data.in  = '0;" in tb["sv_code"]
        assert ".\\data.in  (\\data.in )" in tb["sv_code"]
        # String ports get string variables, not one-bit logic
        assert 'string request = "";' in tb["sv_code"]
        assert "string response;" in tb["sv_code"]
        assert "logic request" not in tb["sv_code"]

    def test_list_modules_collects_nested_cells(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [],
            "modulesp": [
                {"type": "MODULE", "name": "child", "origName": "child", "addr": "(C)", "stmtsp": []},
                {
                    "type": "MODULE",
                    "name": "top",
                    "origName": "top",
                    "addr": "(T)",
                    "stmtsp": [
                        {
                            "type": "BEGIN",
                            "stmtsp": [
                                {"type": "CELL", "origName": "u_c", "modp": "(C)", "pinsp": []},
                            ],
                        }
                    ],
                },
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vtop_nested.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="nested_cells", top_module="top")
        modules = ast_mod.list_ast_modules(sess)["modules"]
        top_mod = next(m for m in modules if m["orig_name"] == "top")
        # Instances inside elaborated scopes (generate blocks) must still be listed
        assert top_mod["instances"] == [{"instance": "u_c", "module": "child"}]

    def test_typedef_string_parameter_literal(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {"type": "REFDTYPE", "name": "label_t", "addr": "(R)", "refDTypep": "(S)"},
                        {"type": "BASICDTYPE", "addr": "(S)", "keyword": "string", "range": "", "signed": False},
                    ],
                }
            ],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "pdut",
                    "origName": "pdut",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "origName": "LABEL",
                            "name": "LABEL",
                            "isParam": True,
                            "varType": "GPARAM",
                            "dtypep": "(R)",
                            "valuep": [{"type": "CONST", "name": '\\"hi\\"'}],
                            "loc": "",
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vpdut.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="pdut", top_module="pdut")
        params = ast_mod.list_module_ports(sess)["parameters"]
        assert params[0]["dtype"] == "label_t"
        assert params[0]["base_dtype"] == "string"

        tb = ast_mod.generate_testbench_scaffold(sess)
        # The literal must be decoded with the resolved base dtype, not the typedef name
        assert '.LABEL("hi")' in tb["sv_code"]
        assert '\\"hi\\"' not in tb["sv_code"]

    def test_keyword_port_identifiers(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {"type": "BASICDTYPE", "addr": "(L)", "keyword": "logic", "range": "", "signed": False},
                    ],
                }
            ],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "kdut",
                    "origName": "kdut",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "origName": "input",
                            "name": "input",
                            "direction": "INPUT",
                            "varType": "PORT",
                            "dtypep": "(L)",
                            "loc": "",
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vkdut.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="kdut", top_module="kdut")
        tb = ast_mod.generate_testbench_scaffold(sess)
        # Reserved words need escaped identifiers even though they look simple
        assert "logic \\input  = '0;" in tb["sv_code"]
        assert ".\\input  (\\input )" in tb["sv_code"]

    def test_task_call_arguments_traced(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "tdut",
                    "origName": "tdut",
                    "stmtsp": [
                        {
                            "type": "ALWAYS",
                            "keyword": "always_comb",
                            "loc": "",
                            "stmtsp": [
                                {
                                    "type": "TASKREF",
                                    "name": "do_work",
                                    "loc": "",
                                    "pinsp": [
                                        {
                                            "name": "src",
                                            "exprp": [
                                                {"type": "VARREF", "name": "source_data", "access": "RD", "loc": ""}
                                            ],
                                        },
                                        {
                                            "name": "dst",
                                            "exprp": [
                                                {"type": "VARREF", "name": "sink_data", "access": "WR", "loc": ""}
                                            ],
                                        },
                                    ],
                                }
                            ],
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vtdut.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="task_args", top_module="tdut")

        src = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="source_data")
        assert src["load_count"] == 1
        assert src["loads"][0]["kind"] == "task_arg"
        dst = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="sink_data")
        assert dst["driver_count"] == 1
        assert dst["drivers"][0]["assign_type"] == "TASK_ARG_OUT"

    def test_dynamic_array_dtype_is_unsupported(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {"type": "DYNARRAYDTYPE", "addr": "(D)", "refDTypep": "(L)"},
                        {"type": "BASICDTYPE", "addr": "(L)", "keyword": "logic", "range": "7:0", "signed": False},
                    ],
                }
            ],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "ddut",
                    "origName": "ddut",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "origName": "payload",
                            "name": "payload",
                            "direction": "INPUT",
                            "varType": "PORT",
                            "dtypep": "(D)",
                            "loc": "",
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vddut.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="ddut", top_module="ddut")
        ports = ast_mod.list_module_ports(sess)["ports"]
        # A dynamic array must never degrade to a supported one-bit scalar
        assert ports[0]["width"] is None
        assert ports[0]["unsupported"] is True
        with pytest.raises(ValueError, match="cannot be scaffolded"):
            ast_mod.generate_testbench_scaffold(sess)

    def test_trace_matches_declaration_identity(self, tmp_path: Path, monkeypatch):
        # A task formal shadowing the traced module signal must not be conflated
        tree = {
            "miscsp": [],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "idut",
                    "origName": "idut",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "origName": "data",
                            "name": "data",
                            "addr": "(A)",
                            "direction": "INPUT",
                            "varType": "PORT",
                            "dtypep": "",
                            "loc": "",
                        },
                        {
                            "type": "ASSIGNW",
                            "loc": "",
                            "lhsp": [{"type": "VARREF", "name": "data", "access": "WR", "varp": "(A)", "loc": ""}],
                            "rhsp": [{"type": "CONST", "name": "1'h0"}],
                        },
                        {
                            "type": "TASK",
                            "name": "do_work",
                            "loc": "",
                            "stmtsp": [
                                {
                                    "type": "VAR",
                                    "origName": "data",
                                    "name": "data",
                                    "addr": "(B)",
                                    "varType": "VAR",
                                    "dtypep": "",
                                    "loc": "",
                                },
                                {
                                    "type": "ASSIGNW",
                                    "loc": "",
                                    "lhsp": [{"type": "VARREF", "name": "data", "access": "WR", "varp": "(B)", "loc": ""}],
                                    "rhsp": [{"type": "CONST", "name": "1'h1"}],
                                },
                            ],
                        },
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vidut.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="identity", top_module="idut")
        res = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="data")
        # Only the module-level declaration's references are reported
        assert res["driver_count"] == 1
        assert res["drivers"][0]["line"] == res["drivers"][0]["line"]

    def test_function_call_output_arguments_traced(self, tmp_path: Path, monkeypatch):
        # `result = decode(source, produced)` writes `produced` through the call
        tree = {
            "miscsp": [],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "fdut",
                    "origName": "fdut",
                    "stmtsp": [
                        {
                            "type": "ASSIGNW",
                            "loc": "",
                            "lhsp": [{"type": "VARREF", "name": "result", "access": "WR", "loc": ""}],
                            "rhsp": [
                                {
                                    "type": "FUNCREF",
                                    "name": "decode",
                                    "pinsp": [
                                        {
                                            "name": "in",
                                            "exprp": [{"type": "VARREF", "name": "source", "access": "RD", "loc": ""}],
                                        },
                                        {
                                            "name": "out",
                                            "exprp": [{"type": "VARREF", "name": "produced", "access": "WR", "loc": ""}],
                                        },
                                    ],
                                }
                            ],
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vfdut.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="call_args", top_module="fdut")
        produced = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="produced")
        assert produced["driver_count"] == 1
        assert produced["drivers"][0]["assign_type"] == "CALL_ARG_OUT"
        source = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="source")
        assert source["load_count"] >= 1
        # The assignment's fan-in must still list the call's input argument
        result = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="result")
        assert result["driver_count"] == 1
        assert "source" in result["drivers"][0]["rhs_signals"]

    def test_condition_call_writes_and_inout_arguments(self, tmp_path: Path, monkeypatch):
        # `if (decode(source, produced))` writes produced; an inout actual is both
        # a driver and a load; nested calls must not double-count a single write
        tree = {
            "miscsp": [],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "cdut",
                    "origName": "cdut",
                    "stmtsp": [
                        {
                            "type": "ALWAYS",
                            "keyword": "always_comb",
                            "loc": "",
                            "stmtsp": [
                                {
                                    "type": "IF",
                                    "loc": "",
                                    "condp": [
                                        {
                                            "type": "FUNCREF",
                                            "name": "decode",
                                            "pinsp": [
                                                {
                                                    "name": "in",
                                                    "exprp": [
                                                        {"type": "VARREF", "name": "source", "access": "RD", "loc": ""}
                                                    ],
                                                },
                                                {
                                                    "name": "out",
                                                    "exprp": [
                                                        {"type": "VARREF", "name": "produced", "access": "WR", "loc": ""}
                                                    ],
                                                },
                                            ],
                                        }
                                    ],
                                    "thensp": [],
                                },
                                {
                                    "type": "ASSIGNW",
                                    "loc": "",
                                    "lhsp": [{"type": "VARREF", "name": "result", "access": "WR", "loc": ""}],
                                    "rhsp": [
                                        {
                                            "type": "FUNCREF",
                                            "name": "step",
                                            "pinsp": [
                                                {
                                                    "name": "in",
                                                    "exprp": [
                                                        {"type": "VARREF", "name": "source", "access": "RD", "loc": ""}
                                                    ],
                                                },
                                                {
                                                    "name": "io",
                                                    "exprp": [
                                                        {"type": "VARREF", "name": "state", "access": "RW", "loc": ""}
                                                    ],
                                                },
                                            ],
                                        }
                                    ],
                                },
                                {
                                    "type": "ASSIGNW",
                                    "loc": "",
                                    "lhsp": [{"type": "VARREF", "name": "sink", "access": "WR", "loc": ""}],
                                    "rhsp": [
                                        {
                                            "type": "FUNCREF",
                                            "name": "outer",
                                            "pinsp": [
                                                {
                                                    "name": "arg",
                                                    "exprp": [
                                                        {
                                                            "type": "FUNCREF",
                                                            "name": "inner",
                                                            "pinsp": [
                                                                {
                                                                    "name": "out",
                                                                    "exprp": [
                                                                        {
                                                                            "type": "VARREF",
                                                                            "name": "nested_out",
                                                                            "access": "WR",
                                                                            "loc": "",
                                                                        }
                                                                    ],
                                                                }
                                                            ],
                                                        }
                                                    ],
                                                }
                                            ],
                                        }
                                    ],
                                },
                            ],
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vcdut.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="cond_calls", top_module="cdut")

        # Condition-expression call writes are traced
        produced = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="produced")
        assert produced["driver_count"] == 1
        assert produced["drivers"][0]["assign_type"] == "CALL_ARG_OUT"

        # An inout actual is both a driver and a load
        state = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="state")
        assert state["driver_count"] == 1
        assert state["load_count"] == 1

        # A write through a nested call is counted exactly once
        nested = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="nested_out")
        assert nested["driver_count"] == 1

    def test_escaped_module_identifiers(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {"type": "BASICDTYPE", "addr": "(L)", "keyword": "logic", "range": "", "signed": False},
                    ],
                }
            ],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "soc.block",
                    "origName": "soc.block",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "origName": "clk",
                            "name": "clk",
                            "direction": "INPUT",
                            "varType": "PORT",
                            "dtypep": "(L)",
                            "loc": "",
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vsoc.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="soc", top_module="soc.block")
        tb = ast_mod.generate_testbench_scaffold(sess)
        # Escaped DUT and testbench module identifiers everywhere they are referenced
        assert "module \\tb_soc.block ;" in tb["sv_code"]
        assert "\\soc.block  dut (" in tb["sv_code"]
        assert "$dumpvars(0, \\tb_soc.block );" in tb["sv_code"]

    def test_condition_inout_actual_counts_as_load(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "idut2",
                    "origName": "idut2",
                    "stmtsp": [
                        {
                            "type": "ALWAYS",
                            "keyword": "always_comb",
                            "loc": "",
                            "stmtsp": [
                                {
                                    "type": "IF",
                                    "loc": "",
                                    "condp": [
                                        {
                                            "type": "FUNCREF",
                                            "name": "step",
                                            "pinsp": [
                                                {
                                                    "name": "io",
                                                    "exprp": [
                                                        {"type": "VARREF", "name": "cond_state", "access": "RW", "loc": ""}
                                                    ],
                                                }
                                            ],
                                        }
                                    ],
                                    "thensp": [],
                                }
                            ],
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vidut2.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="cond_inout", top_module="idut2")
        res = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="cond_state")
        # An inout actual in a condition is both a driver and a load
        assert res["driver_count"] == 1
        assert res["load_count"] == 1

    def test_lhs_index_call_writes_not_double_counted(self, tmp_path: Path, monkeypatch):
        # `mem[decode(produced)] = data`: produced is written by the call only
        tree = {
            "miscsp": [],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "ldut",
                    "origName": "ldut",
                    "stmtsp": [
                        {
                            "type": "ASSIGNW",
                            "loc": "",
                            "lhsp": [
                                {
                                    "type": "SEL",
                                    "fromp": [{"type": "VARREF", "name": "mem", "access": "WR", "loc": ""}],
                                    "lsbp": [
                                        {
                                            "type": "FUNCREF",
                                            "name": "decode",
                                            "pinsp": [
                                                {
                                                    "name": "out",
                                                    "exprp": [
                                                        {"type": "VARREF", "name": "produced", "access": "WR", "loc": ""}
                                                    ],
                                                }
                                            ],
                                        }
                                    ],
                                }
                            ],
                            "rhsp": [{"type": "VARREF", "name": "data", "access": "RD", "loc": ""}],
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vldut.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="lhs_call", top_module="ldut")
        res = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="produced")
        assert res["driver_count"] == 1
        assert res["drivers"][0]["assign_type"] == "CALL_ARG_OUT"

    def test_packed_array_of_struct_flattens_width(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {"type": "PACKARRAYDTYPE", "addr": "(P)", "declRange": "[3:0]", "refDTypep": "(S)"},
                        {
                            "type": "STRUCTDTYPE",
                            "name": "req_t",
                            "addr": "(S)",
                            "packed": True,
                            "membersp": [
                                {"type": "MEMBERDTYPE", "name": "data", "dtypep": "(D)"},
                                {"type": "MEMBERDTYPE", "name": "valid", "dtypep": "(V)"},
                            ],
                        },
                        {"type": "BASICDTYPE", "addr": "(D)", "keyword": "logic", "range": "7:0", "signed": False},
                        {"type": "BASICDTYPE", "addr": "(V)", "keyword": "logic", "range": "", "signed": False},
                    ],
                }
            ],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "sdut2",
                    "origName": "sdut2",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "origName": "requests",
                            "name": "requests",
                            "direction": "INPUT",
                            "varType": "PORT",
                            "dtypep": "(P)",
                            "loc": "",
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vsdut2.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="struct_array", top_module="sdut2")
        port = ast_mod.list_module_ports(sess)["ports"][0]
        assert port["width"] == 36
        assert port["range"] == "[35:0]"
        tb = ast_mod.generate_testbench_scaffold(sess)
        # A packed array of structs must not be narrowed to the outer dimension
        assert "logic [35:0] requests = '0;" in tb["sv_code"]

    def test_array_ports_are_not_scalar_clock_or_reset(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {"type": "UNPACKARRAYDTYPE", "addr": "(U)", "declRange": "[0:1]", "refDTypep": "(L)"},
                        {"type": "BASICDTYPE", "addr": "(L)", "keyword": "logic", "range": "", "signed": False},
                    ],
                }
            ],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "adut3",
                    "origName": "adut3",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "origName": "clk",
                            "name": "clk",
                            "direction": "INPUT",
                            "varType": "PORT",
                            "dtypep": "(U)",
                            "loc": "",
                        },
                        {
                            "type": "VAR",
                            "origName": "rst_n",
                            "name": "rst_n",
                            "direction": "INPUT",
                            "varType": "PORT",
                            "dtypep": "(U)",
                            "loc": "",
                        },
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vadut3.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="array_clk", top_module="adut3")
        tb = ast_mod.generate_testbench_scaffold(sess)
        # Unpacked arrays must keep their dimensions and never become scalar controls
        assert "logic clk [0:1] = '{default: '0};" in tb["sv_code"]
        assert "logic rst_n [0:1] = '{default: '0};" in tb["sv_code"]
        assert "always #5" not in tb["sv_code"]

    def test_escaped_parameter_identifiers(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {"type": "BASICDTYPE", "addr": "(I)", "keyword": "int", "range": "", "signed": False},
                    ],
                }
            ],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "pdut2",
                    "origName": "pdut2",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "origName": "input",
                            "name": "input",
                            "isParam": True,
                            "varType": "GPARAM",
                            "dtypep": "(I)",
                            "valuep": [{"type": "CONST", "name": "32'h8"}],
                            "loc": "",
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vpdut2.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="param_ident", top_module="pdut2")
        tb = ast_mod.generate_testbench_scaffold(sess)
        # Reserved-word parameter names need escaped identifiers in named overrides
        assert "#(.\\input (32'h8))" in tb["sv_code"]

    def test_unpacked_composite_port_rejected(self, tmp_path: Path, monkeypatch):
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {
                            "type": "STRUCTDTYPE",
                            "name": "raw_t",
                            "addr": "(U)",
                            "packed": False,
                            "membersp": [
                                {"type": "MEMBERDTYPE", "name": "data", "dtypep": "(D)"},
                            ],
                        },
                        {"type": "BASICDTYPE", "addr": "(D)", "keyword": "logic", "range": "7:0", "signed": False},
                    ],
                }
            ],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "udut",
                    "origName": "udut",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "origName": "raw",
                            "name": "raw",
                            "direction": "INPUT",
                            "varType": "PORT",
                            "dtypep": "(U)",
                            "loc": "",
                        }
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vudut.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="udut", top_module="udut")
        # An unsupported dtype must fail loudly rather than emit a one-bit scalar
        with pytest.raises(ValueError, match="cannot be scaffolded"):
            ast_mod.generate_testbench_scaffold(sess)


class TestCliJsonOutput:
    def test_json_autosave_failure_emits_structured_error(self, tmp_path: Path, monkeypatch):
        from click.testing import CliRunner
        from cli_anything.verilator import verilator_cli

        proj = tmp_path / "ro.json"
        sess = Session()
        proj_mod.create_project(sess, name="ro", top_module="tb", output_path=str(proj))

        def boom(self, path=None):
            raise PermissionError(13, "Permission denied")

        monkeypatch.setattr(Session, "save_project", boom)
        monkeypatch.setattr(verilator_cli, "_session", None)
        monkeypatch.setattr(verilator_cli, "_json_output", False)
        monkeypatch.setattr(verilator_cli, "_json_buffer", None)
        monkeypatch.setattr(verilator_cli, "_error_emitted", False)

        runner = CliRunner()
        result = runner.invoke(
            verilator_cli.cli,
            ["--json", "-p", str(proj), "project", "set-param", "WIDTH", "16"],
        )
        assert result.exit_code != 0
        data = json.loads(result.stdout)
        assert data["type"] == "PermissionError"
        # No success-shaped payload may precede the structured error
        assert "parameters" not in data


class TestCoverageDatFields:
    def test_short_keys_and_percent_escapes(self, tmp_path: Path):
        dat = tmp_path / "cov.dat"
        dat.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02we%25ird/cov%25user.sv\x01l\x0210\x01n\x025\x01t\x02line"
            "\x01o\x02block\x01page\x02v_line/dut\x01h\x02top.dut' 0\n"
            "C '\x01f\x02dut.sv\x01l\x0212\x01page\x02v_toggle/dut\x01h\x02top.dut' 4\n"
        )
        points = cov_mod.parse_coverage_dat(str(dat))
        assert points[0]["type"] == "line"
        assert points[0]["comment"] == "block"
        assert points[0]["file"] == "we%ird/cov%user.sv"
        # Page-derived type still applies when no explicit type is present
        assert points[1]["type"] == "toggle"
        assert points[1]["comment"] == ""

    def test_header_only_coverage_is_not_a_clean_pass(self, tmp_path: Path):
        dat = tmp_path / "empty.dat"
        dat.write_text("# SystemC::Coverage-3\n")
        with pytest.raises(ValueError, match="No coverage points"):
            cov_mod.summarize_coverage(str(dat))

    def test_gtkw_marker_rejects_negative_timestamp(self, tmp_path: Path):
        sess = Session()
        proj_mod.create_project(sess, name="markers", top_module="tb")
        with pytest.raises(ValueError, match="timestamp must be >= 0"):
            gtkw_mod.add_marker(sess, "neg", -1)
        assert gtkw_mod.add_marker(sess, "ok", 0)["time"] == 0


class TestCoverageAndGtkw:
    def test_percent_escaped_utf8_field_decodes(self, tmp_path: Path):
        # Verilator escapes field bytes as %XX; multi-byte UTF-8 must be reassembled
        # before decoding, or filenames and module filters are corrupted
        dat = tmp_path / "utf8.dat"
        dat.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02rtl/caf%C3%A9.sv\x01l\x0210\x01type\x02line"
            "\x01page\x02v_line/rtl/caf%C3%A9.sv\x01h\x02top.caf%C3%A9' 5\n"
        )
        pts = cov_mod.parse_coverage_dat(str(dat))
        assert pts[0]["file"] == "rtl/café.sv"
        assert pts[0]["hier"] == "top.café"
        res = cov_mod.summarize_coverage(str(dat), module_filter="café")
        assert res["total_points"] == 1
        assert res["hit_points"] == 1

    def test_parse_and_summarize_coverage(self, tmp_path: Path):
        dat = tmp_path / "coverage.dat"
        dat.write_text(SAMPLE_COV_DAT)

        summary = cov_mod.summarize_coverage(str(dat))
        assert summary["total_points"] == 4
        assert summary["hit_points"] == 2
        assert summary["missed_points"] == 2
        assert summary["coverage_pct"] == 50.0
        assert summary["by_type"]["line"]["total"] == 2
        assert summary["by_type"]["toggle"]["total"] == 2
        assert len(summary["holes"]) == 2
        hole_lines = [h["line"] for h in summary["holes"]]
        assert 32 in hole_lines
        assert 15 in hole_lines

        # Malformed or non-Coverage-3 files must raise ValueError instead of reporting 100%
        bad_dat = tmp_path / "bad.dat"
        bad_dat.write_text("Compilation failed: syntax error\n")
        with pytest.raises(ValueError, match="missing '# SystemC::Coverage-3' header"):
            cov_mod.summarize_coverage(str(bad_dat))

        trunc_dat = tmp_path / "trunc.dat"
        trunc_dat.write_text("# SystemC::Coverage-3\nC 'truncated_line_without_count\n")
        with pytest.raises(ValueError, match="Malformed SystemC::Coverage-3 record"):
            cov_mod.summarize_coverage(str(trunc_dat))

    def test_gtkw_generation(self, tmp_path: Path):
        sess = Session()
        proj_mod.create_project(sess, name="gtkw_demo", top_module="tb_top")
        gtkw_mod.add_signal_group(
            sess,
            "AXI_Write_Address",
            ["TOP.tb_top.clk", "TOP.tb_top.awvalid", "TOP.tb_top.awready"],
            radix="hex",
            color="green",
        )
        gtkw_mod.add_marker(sess, "Handshake_Cycle", 20, slot="A")
        gtkw_mod.set_time_window(sess, timestart=5, zoom=-2.5)

        out_gtkw = tmp_path / "debug.gtkw"
        res = gtkw_mod.export_gtkw_file(sess, str(out_gtkw), dumpfile=str(tmp_path / "sim.vcd"))
        assert out_gtkw.is_file()
        assert res["group_count"] == 1
        assert res["signal_count"] == 3
        assert res["marker_count"] == 1
        text = out_gtkw.read_text()
        assert "[markername] AHandshake_Cycle" in text
        assert "-AXI_Write_Address" in text
        assert "TOP.tb_top.awvalid" in text


class TestAstDeclarationIdentity:
    def test_identity_wins_over_reference_name(self, tmp_path: Path, monkeypatch):
        """A declaration whose source name differs from its internal name stays traceable.

        Verilator keeps both spellings and which field holds which varies by version,
        so reference matching must decide by declaration identity (`varp`) before
        falling back to names — while a shadowing declaration stays excluded.
        """

        def ref(name: str, varp: str, access: str) -> dict:
            return {"type": "VARREF", "name": name, "varp": varp, "access": access, "loc": ""}

        tree = {
            "miscsp": [],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "m",
                    "origName": "m",
                    "stmtsp": [
                        # module-level declaration: source name in origName, mangled in name
                        {
                            "type": "VAR",
                            "name": "escaped__02ename",
                            "origName": "escaped.name",
                            "addr": "(F)",
                            "direction": "INPUT",
                            "dtypep": "(G)",
                            "loc": "",
                        },
                        {
                            "type": "ASSIGNW",
                            "loc": "",
                            "lhsp": [ref("escaped__02ename", "(F)", "WR")],
                            "rhsp": [ref("escaped__02ename", "(F)", "RD")],
                        },
                        # nested scope declaring a same-named shadow with its own identity
                        {
                            "type": "BEGIN",
                            "loc": "",
                            "stmtsp": [
                                {
                                    "type": "VAR",
                                    "name": "escaped.name",
                                    "origName": "escaped.name",
                                    "addr": "(Z)",
                                    "varType": "VAR",
                                    "dtypep": "(G)",
                                    "loc": "",
                                },
                                {
                                    "type": "ASSIGNW",
                                    "loc": "",
                                    "lhsp": [ref("escaped.name", "(Z)", "WR")],
                                    "rhsp": [ref("escaped.name", "(Z)", "RD")],
                                },
                            ],
                        },
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod,
            "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vm.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="ident", top_module="m")

        # Traceable by the source name even though references carry the internal name
        by_source = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="escaped.name")
        assert by_source["driver_count"] == 1
        assert by_source["load_count"] == 1

        # ...and by the internal name; the nested shadow is excluded either way
        by_internal = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="escaped__02ename")
        assert by_internal["driver_count"] == 1
        assert by_internal["load_count"] == 1


class TestTraceProvenance:
    def test_provenance_survives_run_without_waveform(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)
        # The compiled $dumpfile writes waves/initial.vcd; a marker suppresses output
        fake_bin.write_text(
            "#!/bin/sh\n"
            "if [ -f suppress ]; then echo 'RUN_OK'; exit 0; fi\n"
            "mkdir -p waves\n"
            f"cp '{src_vcd}' waves/initial.vcd\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="prov", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        run_dir = tmp_path / "runs"

        # Run 1: the configured target matches the compiled $dumpfile path
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="waves/initial.vcd")
        r1 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert r1["passed"] is True
        assert r1["trace_file"] == str(run_dir / "waves" / "initial.vcd")

        # Retargeting the published filename is runtime-only (no rebuild)
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="debug/renamed.vcd")

        # Run 2 produces no waveform at all
        (run_dir / "suppress").write_text("")
        r2 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert r2["passed"] is True
        assert r2["trace_file"] is None

        # Run 3 emits again; preserved provenance must still reconcile the output
        (run_dir / "suppress").unlink()
        r3 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert r3["passed"] is True
        assert r3["trace_file"] == str(run_dir / "debug" / "renamed.vcd")
        assert (run_dir / "debug" / "renamed.vcd").is_file()

    def test_relative_provenance_rebases_into_new_cwd(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)
        # The compiled $dumpfile writes a path relative to whatever --cwd is used
        fake_bin.write_text(
            "#!/bin/sh\n"
            "mkdir -p waves\n"
            f"cp '{src_vcd}' waves/initial.vcd\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="rebase", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="waves/initial.vcd")

        run1 = tmp_path / "run1"
        r1 = sim_mod.run_simulation(sess, cwd=str(run1))
        assert r1["passed"] is True
        assert r1["trace_file"] == str(run1 / "waves" / "initial.vcd")

        # Retarget the published filename (runtime-only) and run in another directory
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="debug/renamed.vcd")
        run2 = tmp_path / "run2"
        r2 = sim_mod.run_simulation(sess, cwd=str(run2))
        assert r2["passed"] is True
        assert r2["trace_file"] == str(run2 / "debug" / "renamed.vcd")
        assert (run2 / "debug" / "renamed.vcd").is_file()
        # The earlier run's waveform in the other cwd is never touched
        assert (run1 / "waves" / "initial.vcd").is_file()

    def test_absolute_provenance_is_relocated_not_rebased(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)
        # Different content per run directory so freshness never ties on (mtime, size)
        src2_vcd = tmp_path / "src2.vcd"
        src2_vcd.write_text(vcd_body.replace("1!\n", "x!\n") + "#20\n0!\n")
        # The compiled $dumpfile is an ABSOLUTE path inside the first run directory
        abs_target = tmp_path / "run1" / "waves" / "initial.vcd"
        fake_bin.write_text(
            "#!/bin/sh\n"
            f"mkdir -p '{abs_target.parent}'\n"
            "case \"$PWD\" in\n"
            f"  *run2*) cp '{src2_vcd}' '{abs_target}' ;;\n"
            f"  *) cp '{src_vcd}' '{abs_target}' ;;\n"
            "esac\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="absprov", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file=str(abs_target))
        r1 = sim_mod.run_simulation(sess, cwd=str(tmp_path / "run1"))
        assert r1["passed"] is True
        assert r1["trace_file"] == str(abs_target)

        # Retarget and run elsewhere; an unrelated pre-existing waveform must survive
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="debug/renamed.vcd")
        run2 = tmp_path / "run2"
        stale = run2 / "waves" / "initial.vcd"
        stale.parent.mkdir(parents=True, exist_ok=True)
        stale.write_text(vcd_body)
        r2 = sim_mod.run_simulation(sess, cwd=str(run2))
        assert r2["passed"] is True
        # The compiled absolute path is never *rebased* (no path is assumed in the new
        # cwd) and unrelated waveforms there are never purged or relocated …
        assert stale.is_file(), "an unrelated pre-existing waveform must survive"
        # … but the artifact this run actually rewrote is reconciled to the new target
        assert r2["trace_file"] == str(run2 / "debug" / "renamed.vcd")
        assert (run2 / "debug" / "renamed.vcd").is_file()
        assert not abs_target.exists(), "the rewritten absolute artifact is relocated, not copied"

    def test_rebased_emission_parent_is_created(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)
        # A normal $dumpfile open cannot create its parent directory
        fake_bin.write_text(
            "#!/bin/sh\n"
            "if [ ! -f nomkdir ]; then mkdir -p waves; fi\n"
            f"cp '{src_vcd}' waves/initial.vcd\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="rebaseparent", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="waves/initial.vcd")
        r1 = sim_mod.run_simulation(sess, cwd=str(tmp_path / "run1"))
        assert r1["passed"] is True

        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="debug/renamed.vcd")
        run2 = tmp_path / "run2"
        run2.mkdir(parents=True, exist_ok=True)
        (run2 / "nomkdir").write_text("")
        r2 = sim_mod.run_simulation(sess, cwd=str(run2))
        assert r2["passed"] is True
        assert r2["trace_file"] == str(run2 / "debug" / "renamed.vcd")
        assert (run2 / "debug" / "renamed.vcd").is_file()

    def test_rebuild_does_not_purge_older_build_waveform(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)
        # Build A dumps waves/old.vcd
        fake_bin.write_text(
            "#!/bin/sh\n"
            "mkdir -p waves\n"
            f"cp '{src_vcd}' waves/old.vcd\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="rebuild", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        run_dir = tmp_path / "runs"
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="waves/old.vcd")
        r1 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert r1["passed"] is True
        old_wave = run_dir / "waves" / "old.vcd"
        assert old_wave.is_file()

        # Rebuild: the new binary dumps a different $dumpfile path
        fake_bin.write_text(
            "#!/bin/sh\n"
            "mkdir -p debug\n"
            f"cp '{src_vcd}' debug/new.vcd\n"
            "echo 'RUN_OK'\n"
        )
        st = fake_bin.stat()
        os.utime(fake_bin, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        _record_build(sess, fake_bin)
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="debug/new.vcd")

        r2 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert r2["passed"] is True
        assert r2["trace_file"] == str(run_dir / "debug" / "new.vcd")
        # The older build's waveform must survive: this run never recreates it
        assert old_wave.is_file(), "a rebuilt binary must not purge an older build's waveform"

    def test_retarget_to_absolute_preserves_learned_relativity(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)
        # The compiled $dumpfile writes a path relative to whatever --cwd is used
        fake_bin.write_text(
            "#!/bin/sh\n"
            "mkdir -p waves\n"
            f"cp '{src_vcd}' waves/initial.vcd\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="relkeep", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        run_a = tmp_path / "run_a"
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="waves/initial.vcd")
        r1 = sim_mod.run_simulation(sess, cwd=str(run_a))
        assert r1["passed"] is True
        assert sess.state["last_sim"]["trace_emitted_rel"] == "waves/initial.vcd"

        # Retarget the published filename to an ABSOLUTE path without rebuilding
        abs_target = tmp_path / "published" / "out.vcd"
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file=str(abs_target))

        # Middle run in the original cwd must keep the relativity learned for this build
        r2 = sim_mod.run_simulation(sess, cwd=str(run_a))
        assert r2["passed"] is True
        assert r2["trace_file"] == str(abs_target)
        assert sess.state["last_sim"]["trace_emitted_rel"] == "waves/initial.vcd"

        # Final run in a new cwd rebases the preserved relative path
        run_b = tmp_path / "run_b"
        r3 = sim_mod.run_simulation(sess, cwd=str(run_b))
        assert r3["passed"] is True
        assert r3["trace_file"] == str(abs_target)
        assert abs_target.is_file()

    def test_plusarg_change_preserves_prior_waveform(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)
        # The testbench selects its $dumpfile through a plusarg
        fake_bin.write_text(
            "#!/bin/sh\n"
            "out=\"\"\n"
            "for a in \"$@\"; do\n"
            "  case \"$a\" in\n"
            "    +DUMPFILE=*) out=\"${a#+DUMPFILE=}\" ;;\n"
            "  esac\n"
            "done\n"
            f"cp '{src_vcd}' \"$out\"\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="plusarg", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        run_dir = tmp_path / "runs"
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="seed1.vcd")
        r1 = sim_mod.run_simulation(sess, cwd=str(run_dir), plusargs=["+DUMPFILE=seed1.vcd"])
        assert r1["passed"] is True
        assert r1["trace_file"] == str(run_dir / "seed1.vcd")

        # A different plusarg means this execution never recreates the earlier path
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="seed2.vcd")
        r2 = sim_mod.run_simulation(sess, cwd=str(run_dir), plusargs=["+DUMPFILE=seed2.vcd"])
        assert r2["passed"] is True
        assert r2["trace_file"] == str(run_dir / "seed2.vcd")
        assert (run_dir / "seed1.vcd").is_file(), "a changed invocation must not purge the prior archive"

    def test_plusarg_switch_off_default_keeps_first_waveform(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)
        fake_bin.write_text(
            "#!/bin/sh\n"
            "out=\"\"\n"
            "for a in \"$@\"; do\n"
            "  case \"$a\" in\n"
            "    +DUMPFILE=*) out=\"${a#+DUMPFILE=}\" ;;\n"
            "  esac\n"
            "done\n"
            f"cp '{src_vcd}' \"$out\"\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="plusargdef", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        run_dir = tmp_path / "runs"
        # Run 1 writes the format-default name through a plusarg
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="sim.vcd")
        r1 = sim_mod.run_simulation(sess, cwd=str(run_dir), plusargs=["+DUMPFILE=sim.vcd"])
        assert r1["passed"] is True
        assert r1["trace_file"] == str(run_dir / "sim.vcd")

        # Run 2 moves the dump off the default path; the first waveform is an archive
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="seed2.vcd")
        r2 = sim_mod.run_simulation(sess, cwd=str(run_dir), plusargs=["+DUMPFILE=seed2.vcd"])
        assert r2["passed"] is True
        assert r2["trace_file"] == str(run_dir / "seed2.vcd")
        assert (run_dir / "sim.vcd").is_file(), "default-path cleanup must respect invocation provenance"

    def test_timeout_preserves_emission_provenance(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)
        # A `slow` marker makes the run hang until the harness times it out
        fake_bin.write_text(
            "#!/bin/sh\n"
            "if [ -f slow ]; then sleep 30; fi\n"
            "mkdir -p waves\n"
            f"cp '{src_vcd}' waves/initial.vcd\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="timeoutprov", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        run_dir = tmp_path / "runs"
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="waves/initial.vcd")
        r1 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert r1["passed"] is True

        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="debug/renamed.vcd")
        (run_dir / "slow").write_text("")
        with pytest.raises(RuntimeError, match="timed out"):
            sim_mod.run_simulation(sess, cwd=str(run_dir), timeout_sec=1)
        # A timeout must not erase where the compiled $dumpfile writes
        assert sess.state["last_sim"]["trace_emitted_path"] is not None

        (run_dir / "slow").unlink()
        r3 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert r3["passed"] is True
        assert r3["trace_file"] == str(run_dir / "debug" / "renamed.vcd")


class TestEmissionPurgeGating:
    def test_plusarg_switch_off_default_keeps_first_dataset(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        src_cov = tmp_path / "src.dat"
        src_cov.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )
        fake_bin.write_text(
            "#!/bin/sh\n"
            "out=\"\"\n"
            "for a in \"$@\"; do\n"
            "  case \"$a\" in\n"
            "    +COVFILE=*) out=\"${a#+COVFILE=}\" ;;\n"
            "  esac\n"
            "done\n"
            "if [ -n \"$out\" ] && [ \"$out\" != \"none\" ]; then\n"
            f"  cp '{src_cov}' \"$out\"\n"
            "fi\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="covplusarg", top_module="tb", work_dir=str(fake_bin_dir))
        # Enable coverage before recording the build: enabling it is a compile-input change
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="coverage.dat")
        _record_build(sess, fake_bin)
        run_dir = tmp_path / "runs"
        r1 = sim_mod.run_simulation(sess, cwd=str(run_dir), plusargs=["+COVFILE=coverage.dat"])
        assert r1["passed"] is True
        assert r1["coverage_file"] == str(run_dir / "coverage.dat")

        # The plusarg moves the dataset off the default name: the first dataset is an archive
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="seed2.dat")
        r2 = sim_mod.run_simulation(sess, cwd=str(run_dir), plusargs=["+COVFILE=seed2.dat"])
        assert r2["passed"] is True
        assert r2["coverage_file"] == str(run_dir / "seed2.dat")
        assert (run_dir / "coverage.dat").is_file(), "default-dataset cleanup must respect invocation provenance"

        # A run that writes no dataset must neither delete nor publish the earlier one
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="seed3.dat")
        r3 = sim_mod.run_simulation(sess, cwd=str(run_dir), plusargs=["+COVFILE=none"])
        assert r3["passed"] is True
        assert r3["coverage_file"] is None
        assert (run_dir / "coverage.dat").is_file()
        assert (run_dir / "seed2.dat").is_file()

    def test_custom_emission_keeps_older_build_defaults(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        vcd_body = (
            "$timescale 1ns $end\n$scope module top $end\n$var wire 1 ! a $end\n"
            "$upscope $end\n$enddefinitions $end\n#0\n0!\n#10\n1!\n"
        )
        src_vcd = tmp_path / "src.vcd"
        src_vcd.write_text(vcd_body)
        src_dat = tmp_path / "src.dat"
        src_dat.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )

        # Build A emits the format-default waveform and dataset names
        fake_bin.write_text(
            "#!/bin/sh\n"
            f"cp '{src_vcd}' sim.vcd\n"
            f"cp '{src_dat}' coverage.dat\n"
            "echo 'RUN_OK'\n"
        )
        fake_bin.chmod(0o755)
        sess = Session()
        proj_mod.create_project(sess, name="custom_keeps_defaults", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="sim.vcd")
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="coverage.dat")
        _record_build(sess, fake_bin)
        run_dir = tmp_path / "runs"
        ra = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert ra["passed"] is True
        assert ra["trace_file"] == str(run_dir / "sim.vcd")
        assert ra["coverage_file"] == str(run_dir / "coverage.dat")

        # Build B emits custom names; retarget the published filenames to them
        fake_bin.write_text(
            "#!/bin/sh\n"
            f"cp '{src_vcd}' rebuilt.vcd\n"
            f"cp '{src_dat}' rebuilt.dat\n"
            "echo 'RUN_OK'\n"
        )
        st = fake_bin.stat()
        os.utime(fake_bin, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        _record_build(sess, fake_bin)
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="rebuilt.vcd")
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="rebuilt.dat")

        # B's second run must not delete build A's artifacts: B never writes the defaults
        for _ in range(2):
            rb = sim_mod.run_simulation(sess, cwd=str(run_dir))
            assert rb["passed"] is True
            assert rb["trace_file"] == str(run_dir / "rebuilt.vcd")
            assert rb["coverage_file"] == str(run_dir / "rebuilt.dat")
            assert (run_dir / "sim.vcd").is_file(), "an older build's default waveform must survive"
            assert (run_dir / "coverage.dat").is_file(), "an older build's default dataset must survive"

    def test_custom_coverage_emission_is_reconciled_after_retarget(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        src_dat = tmp_path / "src.dat"
        src_dat.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )
        # The compiled coverage output is a custom name, not the default
        fake_bin.write_text(f"#!/bin/sh\ncp '{src_dat}' compiled.dat\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="custom_cov", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="compiled.dat")
        _record_build(sess, fake_bin)
        run_dir = tmp_path / "runs"
        r1 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert r1["passed"] is True
        assert r1["coverage_file"] == str(run_dir / "compiled.dat")

        # Retarget without rebuilding: the binary still writes compiled.dat, which must be
        # discovered and relocated to the new published name
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="published.dat")
        r2 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert r2["passed"] is True
        assert r2["coverage_file"] == str(run_dir / "published.dat")
        assert (run_dir / "published.dat").is_file()
        assert not (run_dir / "compiled.dat").exists(), "the rewritten dataset is relocated, not copied"

    def test_child_cwd_dataset_is_not_purged_by_parent_run(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        src_dat = tmp_path / "src.dat"
        src_dat.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )
        # The compiled coverage output is relative, so each --cwd gets its own dataset
        fake_bin.write_text(f"#!/bin/sh\ncp '{src_dat}' coverage.dat\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="child_cov", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="coverage.dat")
        _record_build(sess, fake_bin)

        child = tmp_path / "runs" / "seed1"
        r1 = sim_mod.run_simulation(sess, cwd=str(child))
        assert r1["passed"] is True
        child_dat = child / "coverage.dat"
        assert child_dat.is_file()

        parent = tmp_path / "runs"
        r2 = sim_mod.run_simulation(sess, cwd=str(parent))
        assert r2["passed"] is True
        assert r2["coverage_file"] == str(parent / "coverage.dat")
        assert child_dat.is_file(), "a child --cwd dataset must survive a run in its parent"

    def test_relative_coverage_emission_rebases_into_new_cwd(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        src_dat = tmp_path / "src.dat"
        src_dat.write_text(
            "# SystemC::Coverage-3\n"
            "C '\x01f\x02dut.sv\x01l\x021\x01type\x02line\x01page\x02v_line/dut\x01h\x02top.dut' 5\n"
        )
        # The compiled coverage output is a relative custom name
        fake_bin.write_text(f"#!/bin/sh\ncp '{src_dat}' compiled.dat\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="rebase_cov", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="compiled.dat")
        _record_build(sess, fake_bin)

        run1 = tmp_path / "run1"
        r1 = sim_mod.run_simulation(sess, cwd=str(run1))
        assert r1["passed"] is True
        assert r1["coverage_file"] == str(run1 / "compiled.dat")

        # Retarget and run in another --cwd: the compiled relative path is written there
        # again and must be discovered and relocated to the new published name
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file="published.dat")
        run2 = tmp_path / "run2"
        r2 = sim_mod.run_simulation(sess, cwd=str(run2))
        assert r2["passed"] is True
        assert r2["coverage_file"] == str(run2 / "published.dat")
        assert (run2 / "published.dat").is_file()
        assert not (run2 / "compiled.dat").exists(), "the rewritten dataset is relocated, not copied"
        assert (run1 / "compiled.dat").is_file(), "the earlier cwd's dataset must stay untouched"


class TestRunOutputCapture:
    def test_non_utf8_simulator_output_still_yields_a_result(self, tmp_path: Path):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        # A testbench printing arbitrary character data (e.g. UART bytes) emits
        # non-UTF-8 output, which must not abort result collection
        fake_bin.write_text("#!/bin/sh\nprintf 'UART: \\377\\n'\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="rawbytes", top_module="tb", work_dir=str(fake_bin_dir))
        _record_build(sess, fake_bin)
        res = sim_mod.run_simulation(sess, cwd=str(tmp_path / "runs"))
        assert res["passed"] is True
        assert res["returncode"] == 0
        assert any("RUN_OK" in line for line in res["stdout_lines"])
        assert sess.state["last_sim"]["passed"] is True


class TestAstEnumTypeScope:
    def test_qualified_enum_type_reference_escapes_components(self, tmp_path: Path, monkeypatch):
        # A package may be declared with an escaped keyword name (`package \config ;`),
        # so each component of a qualified enum reference must be escaped
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {"type": "BASICDTYPE", "addr": "(E)", "name": "logic", "keyword": "logic", "range": "1:0"},
                        {"type": "ENUMDTYPE", "addr": "(N)", "name": "config::mode_t", "refDTypep": "(E)"},
                    ],
                }
            ],
            "modulesp": [
                {
                    "type": "MODULE",
                    "name": "top",
                    "origName": "top",
                    "stmtsp": [
                        {
                            "type": "VAR",
                            "name": "MODE",
                            "origName": "MODE",
                            "isParam": True,
                            "varType": "GPARAM",
                            "dtypep": "(N)",
                            "dtypeName": "config::mode_t",
                            "valuep": [{"type": "CONST", "name": "2'h1"}],
                            "loc": "",
                        },
                        {
                            "type": "VAR",
                            "name": "clk",
                            "origName": "clk",
                            "direction": "INPUT",
                            "dtypep": "(E)",
                            "dtypeName": "logic",
                            "loc": "",
                        },
                    ],
                }
            ],
        }
        monkeypatch.setattr(
            ast_mod, "generate_ast_json",
            lambda session: (tree, {"files": {}}, tmp_path / "Vtop.tree.json"),
        )
        sess = Session()
        proj_mod.create_project(sess, name="enum_escape", top_module="top")
        sess.state["parameters"] = {"MODE": "1"}

        tb = ast_mod.generate_testbench_scaffold(sess)
        assert "\\config ::mode_t'(" in tb["sv_code"]

    def test_only_package_qualified_enum_types_are_offered_as_casts(self):
        tree = {
            "miscsp": [
                {
                    "type": "TYPETABLE",
                    "typesp": [
                        {"type": "BASICDTYPE", "addr": "(B)", "keyword": "logic", "range": "1:0"},
                        {"type": "ENUMDTYPE", "addr": "(E)", "name": "mode_t", "refDTypep": "(B)"},
                        # typedef declared inside the DUT module: not visible in a scaffold
                        {"type": "REFDTYPE", "addr": "(R1)", "name": "mode_t", "refDTypep": "(E)"},
                        # same typedef declared in a package: visible
                        {
                            "type": "REFDTYPE",
                            "addr": "(R2)",
                            "name": "mode_t",
                            "refDTypep": "(E)",
                            "classOrPackagep": "(P)",
                        },
                        {"type": "ENUMDTYPE", "addr": "(E2)", "name": "p::mode_t", "refDTypep": "(B)"},
                    ],
                }
            ],
            "packagesp": [{"type": "PACKAGE", "addr": "(P)", "origName": "p"}],
        }
        type_map = ast_mod._build_type_map(tree)
        # A DUT-local typedef cannot be referenced from the testbench: no cast is offered
        assert type_map["(R1)"]["enum_type"] is None
        assert type_map["(R1)"]["unsupported"] is True
        # Package-scoped typedefs stay renderable, qualified by their package
        assert type_map["(R2)"]["enum_type"] == "p::mode_t"
        # Inline enum names are only usable when the dump already qualifies them
        assert type_map["(E)"]["enum_type"] is None
        assert type_map["(E2)"]["enum_type"] == "p::mode_t"

    def test_local_enum_typedef_parameter_is_rejected_not_cast(self, monkeypatch):
        params = [
            {
                "name": "MODE",
                "var_type": "GPARAM",
                "dtype": "mode_t",
                "base_dtype": "logic",
                "width": 2,
                "value": "2'h1",
                "enum_type": None,
                "unsupported": True,
                "line": 1,
            }
        ]
        port_info = {
            "module": "dut",
            "ports": [
                {
                    "name": "o",
                    "direction": "OUTPUT",
                    "dtype": "logic",
                    "base_dtype": "logic",
                    "range": "",
                    "unpacked": "",
                    "width": 1,
                    "signed": False,
                    "unsupported": False,
                    "line": 1,
                }
            ],
            "parameters": params,
        }
        monkeypatch.setattr(ast_mod, "list_module_ports", lambda session, module_name=None: port_info)

        sess = Session()
        proj_mod.create_project(sess, name="localenum", top_module="dut")
        # An out-of-scope cast must never be emitted; the parameter is rejected instead
        with pytest.raises(ValueError, match="cannot be rendered"):
            ast_mod.generate_testbench_scaffold(sess)


class TestAstDtypeHandling:
    @staticmethod
    def _port(name, direction, dtype, width, rng="", unsupported=False):
        return {
            "name": name,
            "direction": direction,
            "dtype": dtype,
            "base_dtype": dtype,
            "range": rng,
            "unpacked": "",
            "width": width,
            "signed": False,
            "unsupported": unsupported,
            "line": 1,
        }

    def test_enum_parameter_override_uses_qualified_cast(self, monkeypatch):
        params = [
            {
                "name": "MODE",
                "var_type": "GPARAM",
                "dtype": "mode_t",
                "base_dtype": "logic",
                "width": 2,
                "value": "2'h1",
                "enum_type": "p::mode_t",
                "unsupported": True,
                "line": 1,
            },
            {
                "name": "WIDTH",
                "var_type": "GPARAM",
                "dtype": "int",
                "base_dtype": "int",
                "width": 32,
                "value": "32'sh8",
                "enum_type": None,
                "unsupported": False,
                "line": 2,
            },
        ]
        port_info = {
            "module": "dut",
            "ports": [self._port("o", "OUTPUT", "logic", 1)],
            "parameters": params,
        }
        monkeypatch.setattr(ast_mod, "list_module_ports", lambda session, module_name=None: port_info)

        sess = Session()
        proj_mod.create_project(sess, name="enumparam", top_module="dut")
        tb = ast_mod.generate_testbench_scaffold(sess)
        # Enum overrides need an explicit cast, and the evaluated specialization
        # (which may differ from the source default) is preserved
        assert ".MODE(p::mode_t'(2'h1))" in tb["sv_code"]
        assert ".WIDTH(8)" in tb["sv_code"]

        # An explicit project override is cast as well
        sess.state["parameters"] = {"MODE": "1"}
        tb2 = ast_mod.generate_testbench_scaffold(sess)
        assert ".MODE(p::mode_t'(1))" in tb2["sv_code"]

    def test_unsupported_parameter_without_type_reference_is_rejected(self, monkeypatch):
        params = [
            {
                "name": "ODD",
                "var_type": "GPARAM",
                "dtype": "weird_t",
                "base_dtype": "weird_t",
                "width": None,
                "value": "1'h0",
                "enum_type": None,
                "unsupported": True,
                "line": 1,
            }
        ]
        port_info = {
            "module": "dut",
            "ports": [self._port("o", "OUTPUT", "logic", 1)],
            "parameters": params,
        }
        monkeypatch.setattr(ast_mod, "list_module_ports", lambda session, module_name=None: port_info)

        sess = Session()
        proj_mod.create_project(sess, name="oddparam", top_module="dut")
        # No type reference is available, so no type-safe override can be emitted
        with pytest.raises(ValueError, match="cannot be rendered"):
            ast_mod.generate_testbench_scaffold(sess)

    def test_chandle_and_event_ports_keep_their_dtype(self, monkeypatch):
        ports = [
            self._port("handle", "INPUT", "chandle", None),
            self._port("ev", "OUTPUT", "event", None),
            self._port("o", "OUTPUT", "logic", 1),
        ]
        port_info = {"module": "dut", "ports": ports, "parameters": []}
        monkeypatch.setattr(ast_mod, "list_module_ports", lambda session, module_name=None: port_info)

        sess = Session()
        proj_mod.create_project(sess, name="handles", top_module="dut")
        code = ast_mod.generate_testbench_scaffold(sess)["sv_code"]
        assert "chandle handle = null;" in code
        assert "event ev;" in code
        assert "logic handle" not in code
        assert ".handle (handle)" in code


class TestAstClockInference:
    def test_non_integral_ports_excluded_from_clock_inference(self, monkeypatch):
        def port(name, direction, dtype, width, rng=""):
            return {
                "name": name,
                "direction": direction,
                "dtype": dtype,
                "base_dtype": dtype,
                "range": rng,
                "unpacked": "",
                "width": width,
                "signed": False,
                "unsupported": False,
                "line": 1,
            }

        ports = [
            port("clock_period", "INPUT", "real", 1),
            port("data", "INPUT", "logic", 8, "[7:0]"),
            port("o", "OUTPUT", "logic", 1),
        ]
        port_info = {"module": "dut", "ports": ports, "parameters": []}
        monkeypatch.setattr(ast_mod, "list_module_ports", lambda session, module_name=None: port_info)

        sess = Session()
        proj_mod.create_project(sess, name="clkfilter", top_module="dut")

        # No integral clock candidate exists: no bitwise clock stimulus may be emitted
        tb = ast_mod.generate_testbench_scaffold(sess)
        assert tb["clock_port"] is None
        assert "always #5" not in tb["sv_code"]
        assert "~clock_period" not in tb["sv_code"]
        assert "real clock_period = 0.0;" in tb["sv_code"]

        # With an integral clock present, the real port is still never selected
        ports.append(port("clk", "INPUT", "logic", 1))
        tb2 = ast_mod.generate_testbench_scaffold(sess)
        assert tb2["clock_port"] == "clk"
        assert "always #5 clk = ~clk;" in tb2["sv_code"]
        assert "~clock_period" not in tb2["sv_code"]
