"""Tests for ZLUDA wrapper discovery, packaging, and Cycles CPU fallback."""

import os
import sys
import tempfile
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


if __name__ == "__main__":
    unittest.main()
