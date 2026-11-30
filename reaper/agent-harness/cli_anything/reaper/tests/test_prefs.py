"""Unit and CLI tests for the prefs (reaper.ini) module."""

import json
import os
import pytest
from click.testing import CliRunner
from cli_anything.reaper.core.prefs import (
    ReaperIni, get_audio_settings, set_audio_system, set_asio_device,
    set_buffer_size, set_sample_rate, set_thread_priority, set_latency_offsets,
    apply_preset, list_presets, latency_table, _calc_latency,
    VALID_BUFFER_SIZES, VALID_SAMPLE_RATES, LATENCY_PRESETS,
)
from cli_anything.reaper.reaper_cli import cli


runner = CliRunner()


# ---------------------------------------------------------------------------
# ReaperIni unit tests
# ---------------------------------------------------------------------------

class TestReaperIni:
    def test_new_file(self, tmp_path):
        path = str(tmp_path / "reaper.ini")
        ini = ReaperIni(path)
        assert not ini._exists

    def test_read_write_key(self, tmp_path):
        path = str(tmp_path / "reaper.ini")
        ini = ReaperIni(path)
        ini.set("audiosystem", "ASIO")
        ini.save(backup=False)
        ini2 = ReaperIni(path)
        assert ini2.get("audiosystem") == "ASIO"

    def test_read_existing_ini(self, tmp_path):
        path = str(tmp_path / "reaper.ini")
        with open(path, "w") as f:
            f.write("[reaper]\nasiodevice=ASIO4ALL v2\nsrate=44100\n")
        ini = ReaperIni(path)
        assert ini.get("asiodevice") == "ASIO4ALL v2"
        assert ini.get("srate") == "44100"

    def test_read_headerless_ini(self, tmp_path):
        """REAPER sometimes writes ini without section header."""
        path = str(tmp_path / "reaper.ini")
        with open(path, "w") as f:
            f.write("asiodevice=ASIO4ALL v2\nsrate=48000\n")
        ini = ReaperIni(path)
        assert ini.get("asiodevice") == "ASIO4ALL v2"

    def test_backup_created(self, tmp_path):
        path = str(tmp_path / "reaper.ini")
        with open(path, "w") as f:
            f.write("[reaper]\nsrate=44100\n")
        ini = ReaperIni(path)
        ini.set("srate", "48000")
        ini.save(backup=True)
        backups = [f for f in os.listdir(tmp_path) if f.startswith("reaper.ini.bak_")]
        assert len(backups) == 1

    def test_no_backup(self, tmp_path):
        path = str(tmp_path / "reaper.ini")
        with open(path, "w") as f:
            f.write("[reaper]\nsrate=44100\n")
        ini = ReaperIni(path)
        ini.set("srate", "48000")
        ini.save(backup=False)
        backups = [f for f in os.listdir(tmp_path) if f.startswith("reaper.ini.bak_")]
        assert len(backups) == 0

    def test_as_dict(self, tmp_path):
        path = str(tmp_path / "reaper.ini")
        with open(path, "w") as f:
            f.write("[reaper]\nsrate=44100\nasiodevice=ASIO4ALL v2\n")
        ini = ReaperIni(path)
        d = ini.as_dict()
        assert d["srate"] == "44100"
        assert d["asiodevice"] == "ASIO4ALL v2"


# ---------------------------------------------------------------------------
# Audio settings unit tests
# ---------------------------------------------------------------------------

class TestAudioSettings:
    def _make_ini(self, tmp_path, content="[reaper]\n"):
        path = str(tmp_path / "reaper.ini")
        with open(path, "w") as f:
            f.write(content)
        return ReaperIni(path)

    def test_get_audio_settings_defaults(self, tmp_path):
        ini = self._make_ini(tmp_path)
        s = get_audio_settings(ini)
        assert "audio_system" in s
        assert "buffer_size" in s
        assert "sample_rate" in s
        assert "latency_ms" in s
        assert "roundtrip_ms" in s

    def test_set_audio_system_asio(self, tmp_path):
        ini = self._make_ini(tmp_path)
        set_audio_system(ini, "asio")
        assert ini.get("audiosystem") == "ASIO"

    def test_set_audio_system_wdm(self, tmp_path):
        ini = self._make_ini(tmp_path)
        set_audio_system(ini, "wdm")
        assert ini.get("audiosystem") == "WDM/KS"

    def test_set_asio_device(self, tmp_path):
        ini = self._make_ini(tmp_path)
        set_asio_device(ini, "ASIO4ALL v2")
        assert ini.get("asiodevice") == "ASIO4ALL v2"
        assert ini.get("audiosystem") == "ASIO"

    def test_set_buffer_size_valid(self, tmp_path):
        ini = self._make_ini(tmp_path)
        for size in [64, 128, 256, 512]:
            set_buffer_size(ini, size)
            assert ini.get("asio_nbufs") == str(size)

    def test_set_buffer_size_invalid(self, tmp_path):
        ini = self._make_ini(tmp_path)
        with pytest.raises(ValueError, match="non-standard"):
            set_buffer_size(ini, 300)

    def test_set_sample_rate_valid(self, tmp_path):
        ini = self._make_ini(tmp_path)
        set_sample_rate(ini, 48000)
        assert ini.get("srate") == "48000"

    def test_set_sample_rate_invalid(self, tmp_path):
        ini = self._make_ini(tmp_path)
        with pytest.raises(ValueError):
            set_sample_rate(ini, 96001)

    def test_set_thread_priority(self, tmp_path):
        ini = self._make_ini(tmp_path)
        set_thread_priority(ini, 3)
        assert ini.get("audiothreadpri") == "3"

    def test_set_thread_priority_invalid(self, tmp_path):
        ini = self._make_ini(tmp_path)
        with pytest.raises(ValueError):
            set_thread_priority(ini, 5)

    def test_set_latency_offsets(self, tmp_path):
        ini = self._make_ini(tmp_path)
        set_latency_offsets(ini, input_ms=1.5, output_ms=2.0)
        assert float(ini.get("asio_inputlatency")) == 1.5
        assert float(ini.get("asio_outputlatency")) == 2.0


# ---------------------------------------------------------------------------
# Latency calc
# ---------------------------------------------------------------------------

class TestLatencyCalc:
    def test_calc_latency(self):
        # 256 samples @ 44100Hz ≈ 5.8ms
        lat = _calc_latency(256, 44100)
        assert 5.0 < lat < 6.5

    def test_calc_latency_128(self):
        lat = _calc_latency(128, 44100)
        assert 2.5 < lat < 3.5

    def test_latency_table_length(self):
        table = latency_table(44100)
        assert len(table) == len(VALID_BUFFER_SIZES)

    def test_latency_table_sorted(self):
        table = latency_table(44100)
        sizes = [row["buffer_size"] for row in table]
        assert sizes == sorted(sizes)


# ---------------------------------------------------------------------------
# Presets
# ---------------------------------------------------------------------------

class TestPresets:
    def _make_ini(self, tmp_path):
        path = str(tmp_path / "reaper.ini")
        with open(path, "w") as f:
            f.write("[reaper]\n")
        return ReaperIni(path)

    def test_list_presets(self):
        presets = list_presets(44100)
        assert len(presets) == len(LATENCY_PRESETS)
        for p in presets:
            assert "latency_ms" in p
            assert "buffer_size" in p

    def test_apply_preset_low(self, tmp_path):
        ini = self._make_ini(tmp_path)
        result = apply_preset(ini, "low", 44100)
        assert result["buffer_size"] == 128
        assert result["latency_ms"] == _calc_latency(128, 44100)

    def test_apply_preset_safe(self, tmp_path):
        ini = self._make_ini(tmp_path)
        result = apply_preset(ini, "safe", 44100)
        assert result["buffer_size"] == 512

    def test_apply_preset_invalid(self, tmp_path):
        ini = self._make_ini(tmp_path)
        with pytest.raises(ValueError):
            apply_preset(ini, "nonexistent")

    def test_preset_sets_thread_priority(self, tmp_path):
        ini = self._make_ini(tmp_path)
        apply_preset(ini, "ultra-low")
        assert ini.get("audiothreadpri") == "3"

    def test_preset_mixing_lower_priority(self, tmp_path):
        ini = self._make_ini(tmp_path)
        apply_preset(ini, "mixing")
        assert ini.get("audiothreadpri") == "2"


# ---------------------------------------------------------------------------
# CLI prefs tests
# ---------------------------------------------------------------------------

class TestPrefsCLI:
    def test_prefs_show_no_ini(self, tmp_path):
        path = str(tmp_path / "nonexistent.ini")
        result = runner.invoke(cli, ["prefs", "show", "--ini", path])
        assert result.exit_code == 0
        assert "ini_path" in result.output

    def test_prefs_show_json(self, tmp_path):
        path = str(tmp_path / "reaper.ini")
        with open(path, "w") as f:
            f.write("[reaper]\nasiodevice=ASIO4ALL v2\nsrate=44100\n")
        result = runner.invoke(cli, ["--json", "prefs", "show", "--ini", path])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["asio_device"] == "ASIO4ALL v2"
        assert data["sample_rate"] == 44100

    def test_prefs_set_buffer_and_rate(self, tmp_path):
        path = str(tmp_path / "reaper.ini")
        result = runner.invoke(cli, [
            "prefs", "set", "--ini", path,
            "--buffer-size", "128", "--sample-rate", "48000", "--no-backup"
        ])
        assert result.exit_code == 0
        ini = ReaperIni(path)
        assert ini.get("asio_nbufs") == "128"
        assert ini.get("srate") == "48000"

    def test_prefs_set_asio_device(self, tmp_path):
        path = str(tmp_path / "reaper.ini")
        result = runner.invoke(cli, [
            "prefs", "set", "--ini", path,
            "--asio-device", "ASIO4ALL v2", "--no-backup"
        ])
        assert result.exit_code == 0
        ini = ReaperIni(path)
        assert ini.get("asiodevice") == "ASIO4ALL v2"
        assert ini.get("audiosystem") == "ASIO"

    def test_prefs_set_no_args_fails(self, tmp_path):
        path = str(tmp_path / "reaper.ini")
        result = runner.invoke(cli, ["prefs", "set", "--ini", path])
        assert result.exit_code != 0

    def test_prefs_asio4all(self, tmp_path):
        path = str(tmp_path / "reaper.ini")
        result = runner.invoke(cli, [
            "prefs", "asio4all", "--ini", path,
            "--buffer-size", "256", "--sample-rate", "44100", "--no-backup"
        ])
        assert result.exit_code == 0
        assert "ASIO4ALL" in result.output
        ini = ReaperIni(path)
        assert ini.get("asiodevice") == "ASIO4ALL v2"
        assert ini.get("asio_nbufs") == "256"

    def test_prefs_preset_low(self, tmp_path):
        path = str(tmp_path / "reaper.ini")
        result = runner.invoke(cli, [
            "prefs", "preset", "low", "--ini", path, "--no-backup"
        ])
        assert result.exit_code == 0
        assert "128" in result.output

    def test_prefs_presets_list(self):
        result = runner.invoke(cli, ["--json", "prefs", "presets"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert len(data) == len(LATENCY_PRESETS)

    def test_prefs_latency_table(self):
        result = runner.invoke(cli, ["prefs", "latency-table"])
        assert result.exit_code == 0
        assert "Buffer" in result.output
        assert "One-way" in result.output

    def test_prefs_latency_table_json(self):
        result = runner.invoke(cli, ["--json", "prefs", "latency-table"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert isinstance(data, list)
        assert len(data) == len(VALID_BUFFER_SIZES)

    def test_full_asio4all_workflow(self, tmp_path):
        """Full workflow: set ASIO4ALL with low latency preset."""
        path = str(tmp_path / "reaper.ini")
        # Step 1: configure ASIO4ALL
        runner.invoke(cli, [
            "prefs", "asio4all", "--ini", path,
            "--buffer-size", "128", "--sample-rate", "44100", "--no-backup"
        ])
        # Step 2: verify settings
        result = runner.invoke(cli, ["--json", "prefs", "show", "--ini", path])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["asio_device"] == "ASIO4ALL v2"
        assert data["buffer_size"] == 128
        assert data["sample_rate"] == 44100
        assert data["latency_ms"] == pytest.approx(2.9, abs=0.5)
