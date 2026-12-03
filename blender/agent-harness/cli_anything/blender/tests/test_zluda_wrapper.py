"""Tests for ZLUDA wrapper discovery, packaging, and Cycles CPU fallback."""

import os
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from importlib import resources
from pathlib import Path
from unittest import mock

from cli_anything.blender.utils import blender_backend, bpy_gen


class TestZludaWrapperDiscovery(unittest.TestCase):
    """Verify wrapper path resolution and executable config parsing."""

    def test_packaged_wrapper_resource_exists(self) -> None:
        """The ZLUDA wrapper batch file must be packaged inside cli_anything.blender.utils."""
        pkg_wrapper = resources.files("cli_anything.blender.utils").joinpath(
            "blender_zluda_headless.bat"
        )
        self.assertTrue(pkg_wrapper.is_file())

    def test_uses_custom_paths_from_wrapper_bat(self) -> None:
        """_find_zluda_wrapper() must validate paths configured in the .bat file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            custom_zluda = tmp / "custom_zluda" / "zluda.exe"
            custom_blender = tmp / "Blender 4.3" / "blender.exe"
            custom_zluda.parent.mkdir(parents=True)
            custom_blender.parent.mkdir(parents=True)
            custom_zluda.write_text("", encoding="utf-8")
            custom_blender.write_text("", encoding="utf-8")

            wrapper = tmp / "blender_zluda_headless.bat"
            wrapper.write_text(
                "@echo off\n"
                "setlocal\n"
                f'set "ZLUDA_EXE={custom_zluda}"\n'
                f'set "BLENDER_EXE={custom_blender}"\n',
                encoding="utf-8",
            )

            env = {
                "CLI_ANYTHING_BLENDER_USE_ZLUDA": "1",
                "CLI_ANYTHING_BLENDER_ZLUDA_WRAPPER": str(wrapper),
            }
            with (
                mock.patch.object(sys, "platform", "win32"),
                mock.patch.dict(os.environ, env, clear=False),
            ):
                os.environ.pop("ZLUDA_EXE", None)
                os.environ.pop("BLENDER_EXE", None)
                found = blender_backend._find_zluda_wrapper()

            self.assertEqual(found, str(wrapper))

    def test_falls_back_to_packaged_wrapper_when_repo_dir_missing(self) -> None:
        """Wheel installs without repo zluda-local/ must resolve packaged wrapper."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            custom_zluda = tmp / "zluda.exe"
            custom_blender = tmp / "blender.exe"
            custom_zluda.write_text("", encoding="utf-8")
            custom_blender.write_text("", encoding="utf-8")

            pkg_wrapper = Path(
                str(
                    resources.files("cli_anything.blender.utils").joinpath(
                        "blender_zluda_headless.bat"
                    )
                )
            )

            env = {
                "CLI_ANYTHING_BLENDER_USE_ZLUDA": "1",
                "ZLUDA_EXE": str(custom_zluda),
                "BLENDER_EXE": str(custom_blender),
            }
            with (
                mock.patch.object(sys, "platform", "win32"),
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch.object(
                    blender_backend,
                    "_candidate_zluda_wrappers",
                    return_value=[tmp / "nonexistent" / "blender_zluda_headless.bat", pkg_wrapper],
                ),
            ):
                os.environ.pop("CLI_ANYTHING_BLENDER_ZLUDA_WRAPPER", None)
                found = blender_backend._find_zluda_wrapper()

            self.assertEqual(found, str(pkg_wrapper))


class TestCyclesDeviceFallback(unittest.TestCase):
    """Verify generated Cycles setup keeps CPU enabled when no GPU is discovered."""

    def _run_cycles_setup(self, devices: list[types.SimpleNamespace]) -> types.SimpleNamespace:
        project = {
            "version": "1.0",
            "scene": {},
            "render": {"engine": "CYCLES", "samples": 16, "use_denoising": False},
            "objects": [],
            "cameras": [],
            "lights": [],
            "materials": [],
            "world": {},
            "keyframes": [],
        }
        lines = bpy_gen._gen_render_settings(project)
        code = "\n".join(lines)

        scene = types.SimpleNamespace(
            render=types.SimpleNamespace(),
            cycles=types.SimpleNamespace(device="CPU"),
        )
        prefs = types.SimpleNamespace(
            compute_device_type=None,
            devices=devices,
            get_devices=lambda: None,
        )
        fake_bpy = types.SimpleNamespace(
            context=types.SimpleNamespace(
                preferences=types.SimpleNamespace(
                    addons={"cycles": types.SimpleNamespace(preferences=prefs)}
                )
            )
        )
        exec(code, {"bpy": fake_bpy, "scene": scene})
        return scene

    def test_cpu_only_host_keeps_cpu_enabled(self) -> None:
        """If CUDA get_devices() returns only CPU, CPU must remain enabled and selected."""
        cpu_dev = types.SimpleNamespace(type="CPU", use=True)
        scene = self._run_cycles_setup([cpu_dev])
        self.assertTrue(cpu_dev.use)
        self.assertEqual(scene.cycles.device, "CPU")

    def test_gpu_host_enables_gpu_and_disables_cpu(self) -> None:
        """If CUDA get_devices() returns a GPU, GPU is enabled and selected."""
        cpu_dev = types.SimpleNamespace(type="CPU", use=True)
        gpu_dev = types.SimpleNamespace(type="CUDA", use=False)
        scene = self._run_cycles_setup([cpu_dev, gpu_dev])
        self.assertFalse(cpu_dev.use)
        self.assertTrue(gpu_dev.use)
        self.assertEqual(scene.cycles.device, "GPU")


class TestDirectZludaAndTimeoutCleanup(unittest.TestCase):
    """Verify ZLUDA runs without cmd.exe and kills its process tree on timeout."""

    def test_build_blender_cmd_invokes_zluda_directly_with_metachar_path(self) -> None:
        """Paths containing '&' must be passed directly to zluda.exe without a .bat."""
        script_path = r"C:\renders&draft\job.py"
        with (
            mock.patch.dict(os.environ, {"BLENDER_EXECUTABLE": ""}, clear=False),
            mock.patch.object(
                blender_backend,
                "_find_zluda_executables",
                return_value=(r"C:\zluda\zluda.exe", r"C:\Blender\blender.exe"),
            ),
        ):
            cmd = blender_backend._build_blender_cmd("--background", "--python", script_path)

        self.assertEqual(
            cmd,
            [
                r"C:\zluda\zluda.exe",
                "--",
                r"C:\Blender\blender.exe",
                "--background",
                "--python",
                script_path,
            ],
        )

    def test_run_subprocess_terminates_child_tree_on_timeout(self) -> None:
        """Timeout must kill descendant processes so pipe EOF does not hang."""
        with tempfile.TemporaryDirectory() as tmpdir:
            pid_file = Path(tmpdir) / "child.pid"
            parent_code = (
                "import subprocess, sys, time; "
                "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
                f"open({str(pid_file)!r}, 'w').write(str(p.pid)); "
                "p.wait()"
            )
            start = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                blender_backend._run_subprocess(
                    [sys.executable, "-c", parent_code],
                    timeout=1,
                )
            elapsed = time.monotonic() - start
            self.assertLess(elapsed, 5.0)

            child_pid = int(pid_file.read_text(encoding="utf-8").strip())
            if sys.platform == "win32":
                check = subprocess.run(
                    ["tasklist", "/FI", f"PID eq {child_pid}", "/NH"],
                    capture_output=True,
                    text=True,
                )
                self.assertNotIn(str(child_pid), check.stdout)

    def test_posix_uses_process_group_and_killpg_on_timeout(self) -> None:
        """On POSIX, _run_subprocess must start a new session and killpg on timeout."""
        fake_proc = mock.MagicMock()
        fake_proc.pid = 42424
        fake_proc.communicate.side_effect = [
            subprocess.TimeoutExpired(cmd=["blender"], timeout=1),
            ("", ""),
        ]

        with (
            mock.patch.object(sys, "platform", "linux"),
            mock.patch.object(subprocess, "Popen", return_value=fake_proc) as popen_mock,
            mock.patch.object(os, "killpg", create=True) as killpg_mock,
            mock.patch.object(signal, "SIGKILL", 9, create=True),
        ):
            with self.assertRaises(subprocess.TimeoutExpired):
                blender_backend._run_subprocess(["blender", "--version"], timeout=1)

        self.assertTrue(popen_mock.call_args.kwargs.get("start_new_session"))
        killpg_mock.assert_called_once_with(42424, 9)

    def test_posix_kills_and_waits_for_process_group_on_keyboard_interrupt(self) -> None:
        """On POSIX, KeyboardInterrupt must killpg and wait for the process before re-raising."""
        fake_proc = mock.MagicMock()
        fake_proc.pid = 51515
        fake_proc.communicate.side_effect = KeyboardInterrupt()

        with (
            mock.patch.object(sys, "platform", "linux"),
            mock.patch.object(subprocess, "Popen", return_value=fake_proc),
            mock.patch.object(os, "killpg", create=True) as killpg_mock,
            mock.patch.object(signal, "SIGKILL", 9, create=True),
        ):
            with self.assertRaises(KeyboardInterrupt):
                blender_backend._run_subprocess(["blender", "--background"], timeout=30)

        killpg_mock.assert_called_once_with(51515, 9)
        fake_proc.wait.assert_called_once_with(timeout=5)


if __name__ == "__main__":
    unittest.main()
