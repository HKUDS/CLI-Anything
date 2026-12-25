"""End-to-end tests invoking real Verilator, verilator_coverage, and CLI subprocesses."""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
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

RTL_FIFO_SV = """\
`timescale 1ns/1ps
module sync_fifo #(
    parameter int DEPTH = 4,
    parameter int WIDTH = 8
) (
    input  logic             clk,
    input  logic             rst_n,
    input  logic             wr_en,
    input  logic [WIDTH-1:0] wr_data,
    input  logic             rd_en,
    output logic [WIDTH-1:0] rd_data,
    output logic             full,
    output logic             empty,
    output logic [2:0]       count
);
    logic [WIDTH-1:0] mem [0:DEPTH-1];
    logic [1:0] wr_ptr, rd_ptr;

    assign full  = (count == DEPTH[2:0]);
    assign empty = (count == 3'd0);
    assign rd_data = mem[rd_ptr];

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wr_ptr <= 2'd0;
            rd_ptr <= 2'd0;
            count  <= 3'd0;
        end else begin
            case ({wr_en && !full, rd_en && !empty})
                2'b10: begin
                    mem[wr_ptr] <= wr_data;
                    wr_ptr      <= wr_ptr + 2'd1;
                    count       <= count + 3'd1;
                end
                2'b01: begin
                    rd_ptr <= rd_ptr + 2'd1;
                    count  <= count - 3'd1;
                end
                2'b11: begin
                    mem[wr_ptr] <= wr_data;
                    wr_ptr      <= wr_ptr + 2'd1;
                    rd_ptr      <= rd_ptr + 2'd1;
                end
                default: ;
            endcase
        end
    end
endmodule
"""

TB_FIFO_SV = """\
`timescale 1ns/1ps
module tb_fifo;
    logic       clk = 0;
    logic       rst_n = 0;
    logic       wr_en = 0;
    logic [7:0] wr_data = 8'h00;
    logic       rd_en = 0;
    logic [7:0] rd_data;
    logic       full;
    logic       empty;
    logic [2:0] count;

    always #5 clk = ~clk;

    sync_fifo #(.DEPTH(4), .WIDTH(8)) dut (
        .clk     (clk),
        .rst_n   (rst_n),
        .wr_en   (wr_en),
        .wr_data (wr_data),
        .rd_en   (rd_en),
        .rd_data (rd_data),
        .full    (full),
        .empty   (empty),
        .count   (count)
    );

    initial begin
        $dumpfile("fifo_sim.vcd");
        $dumpvars(0, tb_fifo);

        #12 rst_n = 1;

        // Push 4 items to reach full
        @(posedge clk); wr_en = 1; wr_data = 8'hA1;
        @(posedge clk); wr_en = 1; wr_data = 8'hB2;
        @(posedge clk); wr_en = 1; wr_data = 8'hC3;
        @(posedge clk); wr_en = 1; wr_data = 8'hD4;
        @(posedge clk); wr_en = 0;

        // Pop 2 items
        @(posedge clk); rd_en = 1;
        @(posedge clk); rd_en = 1;
        @(posedge clk); rd_en = 0;

        #20;
        $display("TEST_PASSED: final count=%0d", count);
        $finish;
    end
endmodule
"""


class TestRealVerilatorPipeline:
    def test_full_soc_fifo_verification_flow(self, tmp_path: Path):
        rtl_file = tmp_path / "sync_fifo.sv"
        tb_file = tmp_path / "tb_fifo.sv"
        rtl_file.write_text(RTL_FIFO_SV)
        tb_file.write_text(TB_FIFO_SV)

        sess = Session()
        proj_path = tmp_path / "fifo_proj.json"
        proj_mod.create_project(
            sess,
            name="fifo_dv",
            top_module="tb_fifo",
            work_dir=str(tmp_path / "obj_dir"),
            trace_format="vcd",
            output_path=str(proj_path),
        )
        proj_mod.add_sources(sess, [str(rtl_file), str(tb_file)])
        proj_mod.configure_trace(sess, enabled=True, fmt="vcd", trace_file=str(tmp_path / "fifo_sim.vcd"))
        proj_mod.configure_coverage(sess, enabled=True, mode="all", dat_file=str(tmp_path / "coverage.dat"))
        sess.save_project()

        # 1. Lint
        lint_res = sim_mod.run_lint(sess)
        assert lint_res["passed"] is True
        assert lint_res["error_count"] == 0

        # 2. Build executable binary with Verilator
        build_res = sim_mod.build_simulation(sess, jobs=4, clean=True)
        assert build_res["success"] is True
        assert Path(build_res["binary"]).is_file()

        # 3. Run simulation
        sim_res = sim_mod.run_simulation(sess, cwd=str(tmp_path))
        assert sim_res["passed"] is True
        assert sim_res["failure_count"] == 0
        vcd_path = tmp_path / "fifo_sim.vcd"
        assert vcd_path.is_file()

        # 4. Headless VCD queries (nWave-like)
        hier = wave_mod.list_hierarchy(str(vcd_path), pattern="*full*")
        assert hier["signal_count"] >= 1

        # Find timestamp when FIFO becomes full (full == 1)
        full_hits = wave_mod.find_condition(str(vcd_path), ["tb_fifo.full==1"])
        assert full_hits["match_count"] >= 1
        first_full_time = full_hits["matches"][0]["time"]
        assert first_full_time > 0

        # Slice signals around the full event
        sliced = wave_mod.query_slice(
            str(vcd_path),
            ["tb_fifo.count", "tb_fifo.full", "tb_fifo.empty", "tb_fifo.wr_data"],
            start_time=0,
            end_time=first_full_time + 20,
            radix="hex",
        )
        assert sliced["sample_count"] >= 4

        # Check X states after reset is released
        x_scan = wave_mod.check_x_states(str(vcd_path), timestamp=first_full_time)
        assert x_scan["x_signal_count"] == 0

        # 5. Coverage summary & annotation via real verilator_coverage
        cov_dat = tmp_path / "coverage.dat"
        assert cov_dat.is_file()
        cov_summary = cov_mod.summarize_coverage(str(cov_dat))
        assert cov_summary["total_points"] > 0
        assert cov_summary["hit_points"] > 0

        ann_dir = tmp_path / "annotated_rtl"
        ann_res = cov_mod.annotate_coverage(str(cov_dat), str(ann_dir))
        assert ann_res["success"] is True
        assert len(ann_res["annotated_files"]) >= 1

        # 5b. Coverage merge across two .dat files
        cov_dat_2 = tmp_path / "coverage_2.dat"
        cov_dat_2.write_text(cov_dat.read_text())
        merged_dat = tmp_path / "merged_coverage.dat"
        merge_res = cov_mod.merge_coverage_files([str(cov_dat), str(cov_dat_2)], str(merged_dat))
        assert merge_res["success"] is True
        assert merged_dat.is_file()
        assert merge_res["total_points"] == cov_summary["total_points"]

        # 5c. Design statistics (--stats --stats-vars)
        stats_res = sim_mod.collect_design_stats(sess)
        assert stats_res["total_user_signals"] > 0
        assert stats_res["total_user_signal_bits"] > 0
        assert Path(stats_res["stats_file"]).is_file()

        # 6. Export GTKWave debug session
        gtkw_mod.add_signal_group(
            sess,
            "FIFO_Status",
            ["TOP.tb_fifo.clk", "TOP.tb_fifo.full", "TOP.tb_fifo.empty", "TOP.tb_fifo.count[2:0]"],
            radix="hex",
            color="red",
        )
        gtkw_mod.add_marker(sess, "FIFO_Full_Reached", first_full_time, slot="A")
        gtkw_file = tmp_path / "fifo_debug.gtkw"
        gtkw_res = gtkw_mod.export_gtkw_file(sess, str(gtkw_file), dumpfile=str(vcd_path))
        assert gtkw_res["gtkw_path"] == str(gtkw_file)
        assert gtkw_file.is_file()


    def test_ast_analysis_tbgen_and_waiver_generation(self, tmp_path: Path):
        rtl_file = tmp_path / "sync_fifo.sv"
        rtl_file.write_text(RTL_FIFO_SV)

        sess = Session()
        proj_mod.create_project(
            sess,
            name="fifo_ast",
            top_module="sync_fifo",
            work_dir=str(tmp_path / "obj_ast"),
        )
        proj_mod.add_sources(sess, [str(rtl_file)])
        # Override parameter WIDTH=16 to verify elaborated bit-width calculation
        proj_mod.set_parameter(sess, "WIDTH", "16")

        # 1. AST modules list
        mods_res = ast_mod.list_ast_modules(sess)
        assert mods_res["module_count"] >= 1
        assert mods_res["modules"][0]["orig_name"] == "sync_fifo"

        # 2. AST ports list (verify WIDTH=16 evaluated wr_data/rd_data to [15:0] / 16 bits)
        ports_res = ast_mod.list_module_ports(sess, module_name="sync_fifo")
        wr_data_port = next(p for p in ports_res["ports"] if p["name"] == "wr_data")
        assert wr_data_port["width"] == 16
        assert wr_data_port["range"] == "[15:0]"

        # 3. AST driver & load tracing for 'count' and LHS array index 'wr_ptr' (mem[wr_ptr] <= wr_data)
        trace_res = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="count", module_name="sync_fifo")
        assert trace_res["driver_count"] >= 2
        assert trace_res["load_count"] >= 2
        driver_lines = [d["line"] for d in trace_res["drivers"]]
        assert all(isinstance(ln, int) and ln > 0 for ln in driver_lines)

        wr_ptr_trace = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="wr_ptr", module_name="sync_fifo")
        assert any(ld["kind"] == "assign_lhs_index" for ld in wr_ptr_trace["loads"])

        clk_trace = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="clk", module_name="sync_fifo")
        assert clk_trace["load_count"] >= 1
        assert any(ld["kind"] == "sensitivity" for ld in clk_trace["loads"])

        # 4. AST zero-hallucination Testbench scaffold generation (including parameter overrides)
        tb_out = tmp_path / "tb_sync_fifo_auto.sv"
        tb_res = ast_mod.generate_testbench_scaffold(sess, module_name="sync_fifo", output_path=str(tb_out))
        assert tb_out.is_file()
        assert tb_res["clock_port"] == "clk"
        assert tb_res["reset_port"] == "rst_n"
        assert "logic [15:0] wr_data" in tb_res["sv_code"]
        assert "sync_fifo #(.DEPTH(4), .WIDTH(16)) dut (" in tb_res["sv_code"]

        # Verify that collect_design_stats rejects failed invocations instead of returning stale stats
        bad_sv = tmp_path / "broken.sv"
        bad_sv.write_text("module sync_fifo; syntax_error_here endmodule\n")
        sess_bad = Session()
        proj_mod.create_project(sess_bad, name="bad_stats", top_module="sync_fifo", work_dir=str(tmp_path / "obj_dir"))
        proj_mod.add_sources(sess_bad, [str(bad_sv)])
        try:
            sim_mod.collect_design_stats(sess_bad)
            assert False, "Expected RuntimeError on broken RTL stats invocation"
        except RuntimeError as exc:
            assert "failed" in str(exc).lower()

        # 5. Waiver file generation via verilator --waiver-output
        warn_sv = tmp_path / "mismatch_name.sv"
        warn_sv.write_text("module other_name(input logic a, output logic b); assign b = a; endmodule\n")
        sess_w = Session()
        proj_mod.create_project(sess_w, name="waive_gen", top_module="other_name", work_dir=str(tmp_path / "obj_w"))
        proj_mod.add_sources(sess_w, [str(warn_sv)])

        vlt_out = tmp_path / "auto_waiver.vlt"
        w_res = sim_mod.generate_lint_waiver(sess_w, output_vlt=str(vlt_out), activate_suggestions=True, attach=True)
        assert vlt_out.is_file()
        assert w_res["rule_count"] >= 1
        assert "DECLFILENAME" in w_res["rules"][0]

        # Re-running lint with the attached waiver should now have 0 warnings
        lint_after = sim_mod.run_lint(sess_w)
        assert lint_after["warning_count"] == 0
        assert lint_after["passed"] is True

    def test_ast_typedef_enum_struct_ports(self, tmp_path: Path):
        rtl = tmp_path / "typedefs.sv"
        rtl.write_text(
            "typedef logic [7:0] byte_t;\n"
            "typedef logic [3:0] lane_t [0:3];\n"
            "typedef struct packed { logic [3:0] hi; logic [4:0] lo; } ps_t;\n"
            "module tdut (\n"
            "    input byte_t b_in,\n"
            "    input lane_t lanes,\n"
            "    input enum logic [2:0] {A=0, B=1} e_in,\n"
            "    input ps_t ps,\n"
            "    output logic [7:0] q\n"
            ");\n"
            "    assign q = b_in;\n"
            "endmodule\n"
        )
        sess = Session()
        proj_mod.create_project(sess, name="tdut", top_module="tdut", work_dir=str(tmp_path / "obj_td"))
        proj_mod.add_sources(sess, [str(rtl)])

        ports = {p["name"]: p for p in ast_mod.list_module_ports(sess)["ports"]}
        # Typedefs resolve through REFDTYPE to the target dtype
        assert ports["b_in"]["width"] == 8
        assert ports["b_in"]["range"] == "[7:0]"
        assert ports["b_in"]["dtype"] == "byte_t"
        assert ports["lanes"]["width"] == 4
        assert ports["lanes"]["unpacked"] == "[0:3]"
        # Enums report their base width but cannot be scaffolded as plain vectors
        assert ports["e_in"]["width"] == 3
        assert ports["e_in"]["unsupported"] is True
        # Verilator does not dump struct member dtypes: width stays unknown, never 1
        assert ports["ps"]["width"] is None
        assert ports["ps"]["unsupported"] is True

        with pytest.raises(ValueError, match="cannot be scaffolded"):
            ast_mod.generate_testbench_scaffold(sess)

    def test_ast_instances_timing_guards_and_display(self, tmp_path: Path):
        rtl = tmp_path / "hier.sv"
        rtl.write_text(
            "module child #(parameter int W = 8) (input logic [W-1:0] d, output logic [W-1:0] q);\n"
            "  assign q = d;\n"
            "endmodule\n"
            "module top (input logic clk, input logic en, input logic [15:0] din,\n"
            "           output logic [15:0] dout);\n"
            "  logic [15:0] mid_q;\n"
            "  logic flag;\n"
            "  child #(.W(16)) u_c (.d(din), .q(mid_q));\n"
            "  always_ff @(posedge clk) begin\n"
            "    if (en) dout <= mid_q; else dout <= dout;\n"
            "    flag <= en;\n"
            "  end\n"
            "  initial $display(\"flag=%b\", flag);\n"
            "endmodule\n"
        )
        sess = Session()
        proj_mod.create_project(sess, name="hier", top_module="top", work_dir=str(tmp_path / "obj_h"))
        proj_mod.add_sources(sess, [str(rtl)])

        # Instance module names come from CELL.modp, not a `modName` field
        modules = ast_mod.list_ast_modules(sess)["modules"]
        top_mod = next(m for m in modules if m["orig_name"] == "top")
        assert top_mod["instances"] == [{"instance": "u_c", "module": "child"}]

        # A single-statement if/else is lowered to an assignment with a COND root
        trace = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="dout")
        assert any("cond(en)" in g for d in trace["drivers"] for g in d["guard_conditions"])
        mid_trace = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="mid_q")
        # The instance output pin drives mid_q; the always_ff reads it
        assert any("instance u_c (child)" in d["process"] for d in mid_trace["drivers"])
        assert any(ld["kind"] == "assign_rhs" for ld in mid_trace["loads"])

        # $display operand reads are loads
        flag_trace = ast_mod.trace_signal_drivers_and_loads(sess, signal_name="flag")
        assert any(ld["kind"] == "system_task" for ld in flag_trace["loads"])

        # Native integral ports report signedness
        ports = {p["name"]: p for p in ast_mod.list_module_ports(sess)["ports"]}
        assert ports["din"]["signed"] is False

    def test_ast_timing_delays_and_string_params(self, tmp_path: Path):
        rtl = tmp_path / "timing.sv"
        rtl.write_text(
            "module top #(parameter string S = \"hi\") (input logic clk, output logic [7:0] q);\n"
            "  logic [7:0] cnt;\n"
            "  always @(posedge clk) begin #1 cnt <= cnt + 8'd1; end\n"
            "  assign q = cnt;\n"
            "endmodule\n"
        )
        sess = Session()
        proj_mod.create_project(sess, name="timing", top_module="top", work_dir=str(tmp_path / "obj_t"))
        proj_mod.add_sources(sess, [str(rtl)])

        # AST generation must accept delay-bearing RTL like lint/build do
        ports = ast_mod.list_module_ports(sess)["ports"]
        assert {p["name"] for p in ports} == {"clk", "q"}

        tb = ast_mod.generate_testbench_scaffold(sess)
        # String parameter overrides must be emitted as valid SV string literals
        assert '.S("hi")' in tb["sv_code"]

        tb_file = tmp_path / "tb_top.sv"
        tb_file.write_text(tb["sv_code"])
        proj_mod.add_sources(sess, [str(tb_file)])
        proj_mod.set_top_module(sess, "tb_top")
        lint = sim_mod.run_lint(sess)
        assert lint["passed"] is True

    def test_waiver_regeneration_preserves_all_directives(self, tmp_path: Path):
        rtl = tmp_path / "warn3.sv"
        rtl.write_text(
            "module other3 (input logic [7:0] a, input logic b, output logic [7:0] y);\n"
            "  assign y = a;\n"
            "endmodule\n"
        )
        sess = Session()
        proj_mod.create_project(sess, name="waiver_dirs", top_module="other3", work_dir=str(tmp_path / "obj_wd"))
        proj_mod.add_sources(sess, [str(rtl)])
        vlt = tmp_path / "dirs.vlt"
        vlt.write_text(
            "`verilator_config\n"
            'lint_off -rule WIDTH -file "*.sv"\n'
            'lint_on -rule WIDTH -file "critical.sv"\n'
            'coverage_off -file "skip.sv"\n'
        )
        sim_mod.generate_lint_waiver(sess, output_vlt=str(vlt), activate_suggestions=True, attach=False)
        content = vlt.read_text()
        # Non-lint_off directives and their relative order must survive regeneration
        assert 'lint_on -rule WIDTH -file "critical.sv"' in content
        assert 'coverage_off -file "skip.sv"' in content
        assert content.index('lint_off -rule WIDTH -file "*.sv"') < content.index("lint_on -rule WIDTH")

    def test_waiver_activation_of_retained_suggestion(self, tmp_path: Path):
        rtl = tmp_path / "warn4.sv"
        rtl.write_text(
            "module other4 (input logic [7:0] a, input logic b, output logic [7:0] y);\n"
            "  assign y = a;\n"
            "endmodule\n"
        )
        sess = Session()
        proj_mod.create_project(sess, name="waiver_activate", top_module="other4", work_dir=str(tmp_path / "obj_wa"))
        proj_mod.add_sources(sess, [str(rtl)])
        vlt = tmp_path / "act.vlt"

        # First pass keeps the generated suggestions commented
        sim_mod.generate_lint_waiver(sess, output_vlt=str(vlt), activate_suggestions=False, attach=False)
        assert "// lint_off" in vlt.read_text()

        # Regenerating with --activate must actually activate the retained suggestion
        sim_mod.generate_lint_waiver(sess, output_vlt=str(vlt), activate_suggestions=True, attach=False)
        second = vlt.read_text()
        assert "// lint_off" not in second
        assert "lint_off -rule UNUSEDSIGNAL" in second

    def test_ast_string_ports(self, tmp_path: Path):
        rtl = tmp_path / "sdut.sv"
        rtl.write_text(
            "module sdut (input string request, output string response, input logic clk);\n"
            "  assign response = request;\n"
            "endmodule\n"
        )
        sess = Session()
        proj_mod.create_project(sess, name="sdut", top_module="sdut", work_dir=str(tmp_path / "obj_s"))
        proj_mod.add_sources(sess, [str(rtl)])

        tb = ast_mod.generate_testbench_scaffold(sess)
        # String ports need string variables, not one-bit logic connections
        assert 'string request = "";' in tb["sv_code"]
        assert "string response;" in tb["sv_code"]
        assert "logic request" not in tb["sv_code"]

        tb_file = tmp_path / "tb_sdut.sv"
        tb_file.write_text(tb["sv_code"])
        proj_mod.add_sources(sess, [str(tb_file)])
        proj_mod.set_top_module(sess, "tb_sdut")
        lint = sim_mod.run_lint(sess)
        assert lint["passed"] is True

    def test_ast_real_typedef_ports(self, tmp_path: Path):
        rtl = tmp_path / "real_td.sv"
        rtl.write_text(
            "typedef real voltage_t;\n"
            "typedef real samples_t [0:3];\n"
            "module rtdut (\n"
            "    input voltage_t vin,\n"
            "    output voltage_t vout,\n"
            "    input samples_t samples,\n"
            "    output logic [7:0] q\n"
            ");\n"
            "    assign vout = vin;\n"
            "    assign q = 8'd0;\n"
            "endmodule\n"
        )
        sess = Session()
        proj_mod.create_project(sess, name="rtdut", top_module="rtdut", work_dir=str(tmp_path / "obj_rt"))
        proj_mod.add_sources(sess, [str(rtl)])

        ports = {p["name"]: p for p in ast_mod.list_module_ports(sess)["ports"]}
        assert ports["vin"]["dtype"] == "voltage_t"
        assert ports["vin"]["base_dtype"] == "real"

        tb = ast_mod.generate_testbench_scaffold(sess)
        # A typedef'd real port must be declared with the base `real` keyword,
        # never collapsed to a one-bit logic connection
        assert "real vin = 0.0;" in tb["sv_code"]
        assert "real vout;" in tb["sv_code"]
        assert "real samples [0:3] = '{default: 0.0};" in tb["sv_code"]
        assert "logic vin" not in tb["sv_code"]

        tb_file = tmp_path / "tb_rtdut.sv"
        tb_file.write_text(tb["sv_code"])
        proj_mod.add_sources(sess, [str(tb_file)])
        proj_mod.set_top_module(sess, "tb_rtdut")
        lint = sim_mod.run_lint(sess)
        assert lint["passed"] is True

    def test_ast_string_parameter_with_inner_quote(self, tmp_path: Path):
        rtl = tmp_path / "quoted.sv"
        rtl.write_text(
            "module qdut #(parameter string Q = \"a\\\"b\") (input logic clk, output logic q);\n"
            "  assign q = clk;\n"
            "endmodule\n"
        )
        sess = Session()
        proj_mod.create_project(sess, name="qdut", top_module="qdut", work_dir=str(tmp_path / "obj_q"))
        proj_mod.add_sources(sess, [str(rtl)])

        tb = ast_mod.generate_testbench_scaffold(sess)
        # Inner quotes stay escaped, so the emitted literal is valid SystemVerilog
        assert '.Q("a\\"b")' in tb["sv_code"]
        tb_file = tmp_path / "tb_qdut.sv"
        tb_file.write_text(tb["sv_code"])
        proj_mod.add_sources(sess, [str(tb_file)])
        proj_mod.set_top_module(sess, "tb_qdut")
        lint = sim_mod.run_lint(sess)
        assert lint["passed"] is True

    def test_waiver_failure_and_undo_restore(self, tmp_path: Path):
        bad = tmp_path / "bad.sv"
        bad.write_text("module bad(; syntax error\n")
        sess = Session()
        proj_mod.create_project(sess, name="waiver_fail", top_module="bad", work_dir=str(tmp_path / "obj_wf"))
        proj_mod.add_sources(sess, [str(bad)])
        hist_before = len(sess.history())
        sess.modified = False

        with pytest.raises(RuntimeError, match="waiver generation failed"):
            sim_mod.generate_lint_waiver(sess, output_vlt=str(tmp_path / "bad.vlt"), attach=True)
        # A failed generation must leave the session untouched
        assert len(sess.history()) == hist_before
        assert sess.modified is False

        good = tmp_path / "warn2.sv"
        good.write_text(
            "module other2 (input logic [7:0] a, input logic b, output logic [7:0] y);\n"
            "  assign y = a;\n"
            "endmodule\n"
        )
        sess2 = Session()
        proj_mod.create_project(sess2, name="waiver_undo", top_module="other2", work_dir=str(tmp_path / "obj_wu"))
        proj_mod.add_sources(sess2, [str(good)])
        hand = tmp_path / "hand.vlt"
        hand.write_text('// hand written\n`verilator_config\nlint_off -rule MYHAND -file "*.sv"\n')
        original = hand.read_text()

        sim_mod.generate_lint_waiver(sess2, output_vlt=str(hand), attach=False)
        assert hand.read_text() != original
        # Undo restores a file the session had never mirrored
        sess2.undo()
        assert hand.read_text() == original

        # Generating an attached waiver for a path that did not exist is undoable:
        # undo removes the file it created
        fresh = tmp_path / "fresh.vlt"
        sim_mod.generate_lint_waiver(sess2, output_vlt=str(fresh), attach=True)
        assert fresh.is_file()
        sess2.undo()
        assert not fresh.exists()

    def test_assertion_failures_fail_the_run(self, tmp_path: Path):
        dut = tmp_path / "dut_a.sv"
        dut.write_text(
            "module dut_a (input logic clk, output logic q);\n"
            "  always_ff @(posedge clk) q <= 1'b1;\n"
            "endmodule\n"
        )
        tb = tmp_path / "tb_a.sv"
        tb.write_text(
            "module tb_a;\n"
            "  logic clk = 0;\n"
            "  logic q;\n"
            "  dut_a dut (.clk(clk), .q(q));\n"
            "  always #5 clk = ~clk;\n"
            "  initial begin\n"
            "    #12;\n"
            "    assert (q === 1'b0) else $error(\"assert boom\");\n"
            "    $finish;\n"
            "  end\n"
            "endmodule\n"
        )
        sess = Session()
        proj_mod.create_project(sess, name="asserts", top_module="tb_a", work_dir=str(tmp_path / "obj_a"))
        proj_mod.add_sources(sess, [str(dut), str(tb)])
        build = sim_mod.build_simulation(sess)
        assert build["success"] is True
        res = sim_mod.run_simulation(sess, cwd=str(tmp_path / "run_a"))
        # Default flags enable assertions, so a failing assert cannot pass silently
        assert res["passed"] is False
        assert res["failure_count"] >= 1

    def test_waiver_regeneration_preserves_rules_and_undo(self, tmp_path: Path):
        rtl = tmp_path / "warn.sv"
        rtl.write_text(
            "module other_name (input logic [7:0] a, input logic b, output logic [7:0] y);\n"
            "  assign y = a;\n"
            "endmodule\n"
        )
        sess = Session()
        proj_mod.create_project(sess, name="waivers", top_module="other_name", work_dir=str(tmp_path / "obj_w"))
        proj_mod.add_sources(sess, [str(rtl)])
        vlt = tmp_path / "regen.vlt"
        proj_mod.append_waiver_rule(sess, str(vlt), "WIDTHTRUNC")
        assert "WIDTHTRUNC" in vlt.read_text()

        sim_mod.generate_lint_waiver(sess, output_vlt=str(vlt), activate_suggestions=True, attach=True)
        regenerated = vlt.read_text()
        # User-authored rules survive regeneration
        assert "WIDTHTRUNC" in regenerated
        assert "UNUSEDSIGNAL" in regenerated

        # The session mirrors the regenerated file, so undo restores content
        # instead of deleting a file the generator wrote
        sess.undo()
        assert vlt.is_file()

    def test_ast_tbgen_unpacked_array_ports(self, tmp_path: Path):
        rtl = tmp_path / "array_dut.sv"
        rtl.write_text(
            "module array_dut(\n"
            "    input logic clk,\n"
            "    input logic [7:0] lanes [0:3],\n"
            "    output logic [7:0] dout [0:1],\n"
            "    input int data_i,\n"
            "    output int data_o,\n"
            "    input longint long_i,\n"
            "    input shortint short_i,\n"
            "    input time time_i,\n"
            "    output byte byte_o,\n"
            "    input logic [1:0][7:0] packed_lanes,\n"
            "    output logic [2:0][3:0] packed_dout,\n"
            "    input real vin,\n"
            "    output real vout,\n"
            "    input real samples [0:3],\n"
            "    output real obs [0:1]\n"
            ");\n"
            "    assign dout[0] = lanes[0];\n"
            "    assign dout[1] = lanes[1];\n"
            "    assign data_o = data_i;\n"
            "    assign byte_o = data_i[7:0];\n"
            "    assign packed_dout = packed_lanes[11:0];\n"
            "    assign vout = vin;\n"
            "    assign obs[0] = samples[0];\n"
            "    assign obs[1] = samples[1];\n"
            "endmodule\n"
        )
        sess = Session()
        proj_mod.create_project(
            sess, name="array_dut", top_module="array_dut", work_dir=str(tmp_path / "obj_arr")
        )
        proj_mod.add_sources(sess, [str(rtl)])

        ports_res = ast_mod.list_module_ports(sess)
        ports_by_name = {p["name"]: p for p in ports_res["ports"]}
        lanes = next(p for p in ports_res["ports"] if p["name"] == "lanes")
        assert lanes["width"] == 8
        assert lanes["range"] == "[7:0]"
        assert lanes["unpacked"] == "[0:3]"

        tb = ast_mod.generate_testbench_scaffold(sess)
        assert "logic [7:0] lanes [0:3] = '{default: '0};" in tb["sv_code"]
        assert "logic [7:0] dout [0:1];" in tb["sv_code"]
        assert ".lanes (lanes)" in tb["sv_code"]
        # Native integral ports without explicit ranges keep their elaborated widths
        # and report unknown signedness (Verilator dumps none)
        assert ports_by_name["data_i"]["signed"] is None
        assert "logic [31:0] data_i = '0;" in tb["sv_code"]
        assert "logic [31:0] data_o;" in tb["sv_code"]
        assert "logic [63:0] long_i = '0;" in tb["sv_code"]
        assert "logic [15:0] short_i = '0;" in tb["sv_code"]
        assert "logic [63:0] time_i = '0;" in tb["sv_code"]
        assert "logic [7:0] byte_o;" in tb["sv_code"]
        # Multidimensional packed ports keep every dimension and the full width
        packed = next(p for p in ports_res["ports"] if p["name"] == "packed_lanes")
        assert packed["width"] == 16
        assert packed["range"] == "[1:0][7:0]"
        assert "logic [1:0][7:0] packed_lanes = '0;" in tb["sv_code"]
        assert "logic [2:0][3:0] packed_dout;" in tb["sv_code"]
        # Real-valued ports keep their dtype instead of collapsing to one-bit logic
        assert "real vin = 0.0;" in tb["sv_code"]
        assert "real vout;" in tb["sv_code"]
        # Real array ports keep their unpacked dimensions and an array initializer
        assert "real samples [0:3] = '{default: 0.0};" in tb["sv_code"]
        assert "real obs [0:1];" in tb["sv_code"]

        # The generated scaffold must actually compile against the array-ported DUT
        tb_file = tmp_path / "tb_array_dut.sv"
        tb_file.write_text(tb["sv_code"])
        proj_mod.add_sources(sess, [str(tb_file)])
        proj_mod.set_top_module(sess, "tb_array_dut")
        lint = sim_mod.run_lint(sess)
        assert lint["passed"] is True

    def test_tbgen_escaped_dumpfile_compiles(self, tmp_path: Path):
        rtl = tmp_path / "esc_dut.sv"
        rtl.write_text(
            "module esc_dut(input logic clk, output logic q);\n"
            "    always_ff @(posedge clk) q <= ~q;\n"
            "endmodule\n"
        )
        sess = Session()
        proj_mod.create_project(
            sess, name="esc_dut", top_module="esc_dut", work_dir=str(tmp_path / "obj_esc")
        )
        proj_mod.add_sources(sess, [str(rtl)])

        # A legal filename with a quote and a backslash must produce valid SystemVerilog
        tb = ast_mod.generate_testbench_scaffold(sess, vcd_name='waves/a"b\\c.vcd')
        assert '$dumpfile("waves/a\\"b\\\\c.vcd");' in tb["sv_code"]

        tb_file = tmp_path / "tb_esc_dut.sv"
        tb_file.write_text(tb["sv_code"])
        proj_mod.add_sources(sess, [str(tb_file)])
        proj_mod.set_top_module(sess, "tb_esc_dut")
        lint = sim_mod.run_lint(sess)
        assert lint["passed"] is True


class TestCliSubprocess:
    def test_cli_json_commands(self, tmp_path: Path):
        proj_path = tmp_path / "cli_sub.json"
        cmd_base = [sys.executable, "-m", "cli_anything.verilator", "--json", "-p", str(proj_path)]

        # Version check
        ver_proc = subprocess.run(cmd_base + ["sim", "version"], capture_output=True, text=True, check=True)
        ver_data = json.loads(ver_proc.stdout)
        assert "Verilator" in ver_data["raw"]

        # Create project via CLI
        new_proc = subprocess.run(
            cmd_base + ["project", "new", "--name", "cli_proj", "--top", "tb_fifo"],
            capture_output=True,
            text=True,
            check=True,
        )
        new_data = json.loads(new_proc.stdout)
        assert new_data["name"] == "cli_proj"
        assert proj_path.is_file()

    def test_cli_json_project_load_error(self, tmp_path: Path):
        # Malformed and invalid project JSON must produce structured errors, not tracebacks
        for content in ("{not valid json", "{}"):
            broken = tmp_path / "broken.json"
            broken.write_text(content)
            cmd = [
                sys.executable, "-m", "cli_anything.verilator",
                "--json", "-p", str(broken), "project", "info",
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            assert proc.returncode != 0
            data = json.loads(proc.stdout)
            assert "error" in data and "type" in data
            assert "Traceback" not in proc.stderr

    def test_cli_json_repl_responds_per_command(self, tmp_path: Path):
        # The explicit `repl` subcommand must stream each JSON response immediately,
        # not buffer until quit
        cmd = [sys.executable, "-m", "cli_anything.verilator", "--json", "repl"]
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        try:
            proc.stdin.write("new live tb\n")
            proc.stdin.flush()
            # Accumulate output until the command's JSON response arrives — before quit
            seen = ""
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and '"name": "live"' not in seen:
                ready, _, _ = select.select([proc.stdout], [], [], 1)
                if ready:
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    seen += chunk.decode("utf-8", errors="replace")
            assert '"name": "live"' in seen, "REPL produced no response before quit"
            proc.stdin.write("quit\n")
            proc.stdin.flush()
            proc.wait(timeout=30)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)

    def test_cli_json_usage_error(self, tmp_path: Path):
        # Click usage errors must also answer with structured JSON in --json mode
        cmd = [
            sys.executable, "-m", "cli_anything.verilator",
            "--json", "sim", "run", "--timeout", "abc",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        # Usage errors keep click's exit code and name the offending option
        assert proc.returncode == 2
        data = json.loads(proc.stdout)
        assert "error" in data and "type" in data
        assert "--timeout" in data["error"]

    def test_cli_json_repl_stdout_is_pure_json(self, tmp_path: Path):
        # In --json mode the REPL must not emit a banner, prompt, or goodbye
        cmd = [sys.executable, "-m", "cli_anything.verilator", "--json", "repl"]
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        try:
            proc.stdin.write("new pure tb\n")
            proc.stdin.flush()
            seen = ""
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and '"name": "pure"' not in seen:
                ready, _, _ = select.select([proc.stdout], [], [], 1)
                if ready:
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    seen += chunk.decode("utf-8", errors="replace")
            assert '"name": "pure"' in seen
            # No human decorations may precede or surround the JSON response
            assert "❯" not in seen
            assert "cli-anything" not in seen.lower() or seen.lstrip().startswith("{")
            assert seen.lstrip().startswith("{")
            proc.stdin.write("quit\n")
            proc.stdin.flush()
            out_rest = proc.stdout.read()
            proc.wait(timeout=30)
            assert "❯" not in out_rest
            assert "Goodbye" not in out_rest
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)

    def test_cli_json_repl_error_response(self, tmp_path: Path):
        # A failing REPL command must answer with structured JSON and keep the
        # session alive for the next command
        cmd = [sys.executable, "-m", "cli_anything.verilator", "--json", "repl"]
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )

        def read_until(marker: str, timeout: float = 30.0) -> str:
            seen = ""
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline and marker not in seen:
                ready, _, _ = select.select([proc.stdout], [], [], 1)
                if ready:
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    seen += chunk.decode("utf-8", errors="replace")
            return seen

        try:
            proc.stdin.write("info\n")  # no project open -> raises
            proc.stdin.flush()
            err_out = read_until('"error"')
            assert '"error"' in err_out, "REPL emitted no structured error"
            assert '"type"' in err_out

            # Session must survive the failure and still answer the next command
            proc.stdin.write("new live tb\n")
            proc.stdin.flush()
            ok_out = read_until('"name": "live"')
            assert '"name": "live"' in ok_out
            proc.stdin.write("quit\n")
            proc.stdin.flush()
            proc.wait(timeout=30)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)


class TestAstIdentifierHandling:
    def test_escaped_and_colliding_port_names(self, tmp_path: Path):
        rtl = tmp_path / "esc_dut.sv"
        rtl.write_text(
            "module esc_dut(\n"
            "    input \\in.a ,\n"
            "    input dut,\n"
            "    output \\out.b \n"
            ");\n"
            "    assign \\out.b = \\in.a ^ dut;\n"
            "endmodule\n"
        )
        sess = Session()
        proj_mod.create_project(
            sess, name="esc_dut", top_module="esc_dut", work_dir=str(tmp_path / "obj_esc")
        )
        proj_mod.add_sources(sess, [str(rtl)])

        ports = {p["name"] for p in ast_mod.list_module_ports(sess)["ports"]}
        # Source names must be exposed, never Verilator's mangled internal form
        assert ports == {"in.a", "dut", "out.b"}

        tb = ast_mod.generate_testbench_scaffold(sess)
        code = tb["sv_code"]
        assert "__02e" not in code
        assert "logic \\in.a " in code
        # A port named `dut` must not collide with the instance identifier
        assert "esc_dut dut (" not in code
        assert "esc_dut dut_inst1 (" in code

        tb_file = tmp_path / "tb_esc_dut.sv"
        tb_file.write_text(code)
        proj_mod.add_sources(sess, [str(tb_file)])
        proj_mod.set_top_module(sess, tb["tb_module"])
        lint = sim_mod.run_lint(sess)
        assert lint["passed"] is True

        # Tracing resolves declarations by their source name
        sess2 = Session()
        proj_mod.create_project(
            sess2, name="esc_trace", top_module="esc_dut", work_dir=str(tmp_path / "obj_esc2")
        )
        proj_mod.add_sources(sess2, [str(rtl)])
        assert ast_mod.trace_signal_drivers_and_loads(sess2, signal_name="in.a")["load_count"] >= 1
        assert ast_mod.trace_signal_drivers_and_loads(sess2, signal_name="out.b")["driver_count"] >= 1


class TestAstEnumParameters:
    def test_enum_parameter_cast_scaffold_lints(self, tmp_path: Path):
        pkg = tmp_path / "modes.sv"
        pkg.write_text(
            "package modes;\n"
            "  typedef enum logic [1:0] { MODE_A = 2'd0, MODE_B = 2'd1 } mode_t;\n"
            "endpackage\n"
        )
        rtl = tmp_path / "enum_dut.sv"
        rtl.write_text(
            "module enum_dut #(parameter modes::mode_t MODE = modes::MODE_A)\n"
            "    (input logic clk, output logic [MODE == modes::MODE_B ? 15 : 7 : 0] dout);\n"
            "  assign dout = '0;\n"
            "endmodule\n"
        )
        sess = Session()
        proj_mod.create_project(
            sess, name="enum_dut", top_module="enum_dut", work_dir=str(tmp_path / "obj_enum")
        )
        proj_mod.add_sources(sess, [str(pkg), str(rtl)])

        tb = ast_mod.generate_testbench_scaffold(sess)
        # A package-qualified cast keeps the enum override type-safe
        assert "modes::mode_t'(" in tb["sv_code"]

        tb_file = tmp_path / "tb_enum_dut.sv"
        tb_file.write_text(tb["sv_code"])
        proj_mod.add_sources(sess, [str(tb_file)])
        proj_mod.set_top_module(sess, tb["tb_module"])
        lint = sim_mod.run_lint(sess)
        assert lint["passed"] is True
