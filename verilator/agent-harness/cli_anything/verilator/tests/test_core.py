"""Unit tests for cli-anything-verilator core modules (synthetic data, no external binary required)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from cli_anything.verilator.core import ast_analyzer as ast_mod
from cli_anything.verilator.core import coverage as cov_mod
from cli_anything.verilator.core import gtkw as gtkw_mod
from cli_anything.verilator.core import project as proj_mod
from cli_anything.verilator.core import sim as sim_mod
from cli_anything.verilator.core import wave as wave_mod
from cli_anything.verilator.core.session import Session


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
        run_dir = tmp_path / "runs"
        res_a = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res_a["passed"] is True
        trace_a = res_a["trace_file"]
        cov_a = res_a["coverage_file"]
        assert trace_a and Path(trace_a).is_file()
        assert cov_a and Path(cov_a).is_file()

        # A second run replaces both artifacts with different content
        fake_bin.write_text(f"#!/bin/sh\ncp '{bad_vcd}' sim.vcd\ncp '{bad_cov}' coverage.dat\necho 'RUN_OK'\n")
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
        # The testbench still dumps the default literal name after a trace-config rename
        fake_bin.write_text(f"#!/bin/sh\ncp '{src_vcd}' sim.vcd\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="trace_rename", top_module="tb", work_dir=str(fake_bin_dir))
        sess.state["last_build"] = {
            "success": True,
            "binary": str(fake_bin),
            "binary_mtime_ns": fake_bin.stat().st_mtime_ns,
            "elapsed_sec": 0.1,
        }
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file="renamed.vcd")
        run_dir = tmp_path / "runs"
        res = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res["passed"] is True
        assert res["trace_file"] == str(run_dir / "renamed.vcd")
        assert (run_dir / "renamed.vcd").is_file()
        assert not (run_dir / "sim.vcd").exists()

        # A pre-existing default trace must be purged, not published, when the run writes nothing
        fake_bin.write_text("#!/bin/sh\necho 'RUN_OK'\n")
        sess.state["last_build"]["binary_mtime_ns"] = fake_bin.stat().st_mtime_ns
        (run_dir / "sim.vcd").write_text(vcd_body)
        res2 = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res2["trace_file"] is None
        assert not (run_dir / "sim.vcd").exists()

    def test_run_rejects_uncleanable_stale_artifacts(self, tmp_path: Path, monkeypatch):
        fake_bin_dir = tmp_path / "obj_dir"
        fake_bin_dir.mkdir(parents=True)
        fake_bin = fake_bin_dir / "Vtb"
        fake_bin.write_text("#!/bin/sh\necho 'RUN_OK'\n")
        fake_bin.chmod(0o755)

        sess = Session()
        proj_mod.create_project(sess, name="uncleanable", top_module="tb", work_dir=str(fake_bin_dir))
        run_dir = tmp_path / "runs"
        run_dir.mkdir()
        stale_vcd = run_dir / "sim.vcd"
        stale_vcd.write_text("$enddefinitions $end\n")

        # Simulate an unprivileged run in a read-only directory: unlink fails, so the
        # run must surface the cleanup failure instead of publishing the stale file
        orig_unlink = Path.unlink

        def guarded_unlink(self, *args, **kwargs):
            if self.resolve() == stale_vcd.resolve():
                raise PermissionError(13, "Permission denied")
            return orig_unlink(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", guarded_unlink)
        with pytest.raises(RuntimeError, match="Cannot remove previous simulation artifact"):
            sim_mod.run_simulation(sess, cwd=str(run_dir))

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
        run_dir = tmp_path / "runs"
        res_a = sim_mod.run_simulation(sess, cwd=str(run_dir))
        assert res_a["passed"] is True

        # Another live session overwrites the shared artifacts; this session stays open
        fake_bin.write_text(f"#!/bin/sh\ncp '{bad_vcd}' sim.vcd\ncp '{bad_cov}' coverage.dat\necho 'RUN_OK'\n")
        sess_b = Session()
        proj_mod.create_project(sess_b, name="live_b", top_module="tb", work_dir=str(fake_bin_dir))
        proj_mod.configure_coverage(sess_b, enabled=True, mode="all")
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
        res_a = sim_mod.run_simulation(sess, cwd=str(tmp_path / "first"))
        assert res_a["trace_file"] and res_a["coverage_file"]

        # The latest run fails in another directory without producing artifacts;
        # the earlier files still exist but must not be auto-selected
        fake_bin.write_text("#!/bin/sh\nexit 1\n")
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


class TestCoverageAndGtkw:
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
