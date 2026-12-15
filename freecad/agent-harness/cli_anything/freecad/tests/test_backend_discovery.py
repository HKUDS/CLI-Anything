"""Executable discovery against isolated Windows installation trees."""

import glob
from types import SimpleNamespace

import pytest

from cli_anything.freecad.utils import freecad_backend as backend


@pytest.fixture
def windows_installs(tmp_path, monkeypatch):
    roots = {
        "ProgramFiles": tmp_path / "Program Files",
        "ProgramFiles(x86)": tmp_path / "Program Files (x86)",
        "LOCALAPPDATA": tmp_path / "User [CAD]" / "AppData" / "Local",
    }
    for name, path in roots.items():
        monkeypatch.setenv(name, str(path))
    monkeypatch.delenv("ProgramW6432", raising=False)
    monkeypatch.delenv("FREECAD_PATH", raising=False)
    monkeypatch.setattr(backend.platform, "system", lambda: "Windows")
    monkeypatch.setattr(backend.shutil, "which", lambda _: None)

    def isolated_glob(pattern):
        # Keep the pre-fix hard-coded paths from finding host installations.
        if pattern.startswith(("C:/Program Files/", "C:/Program Files (x86)/")):
            return []
        return glob.glob(pattern)

    monkeypatch.setattr(
        backend, "glob", SimpleNamespace(glob=isolated_glob, escape=glob.escape)
    )
    return roots


def _binary(root, name):
    path = root / "FreeCAD 1.1" / "bin" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"test executable; never launched")
    return path


@pytest.mark.parametrize("gui_required", [False, True])
def test_user_installation_selects_the_requested_executable(
    windows_installs, gui_required
):
    root = windows_installs["LOCALAPPDATA"] / "Programs"
    console = _binary(root, "FreeCADCmd.exe")
    gui = _binary(root, "FreeCAD.exe")
    expected = gui if gui_required else console
    assert backend.find_freecad(gui_required=gui_required) == str(expected.resolve())


@pytest.mark.parametrize("gui_required", [False, True])
@pytest.mark.parametrize("name", ["FreeCADCmd.exe", "FreeCAD.exe"])
def test_user_installation_with_only_one_executable(
    windows_installs, gui_required, name
):
    binary = _binary(windows_installs["LOCALAPPDATA"] / "Programs", name)
    assert backend.find_freecad(gui_required=gui_required) == str(binary.resolve())


@pytest.mark.parametrize("gui_required", [False, True])
def test_machine_installation_respects_gui_preference(
    windows_installs, monkeypatch, gui_required
):
    root = windows_installs["ProgramFiles"]
    console = _binary(root, "FreeCADCmd.exe")
    gui = _binary(root, "FreeCAD.exe")

    def machine_glob(pattern):
        # Map standard machine locations to real files so the original lookup
        # can find both executables too: its failure must be wrong selection.
        if pattern.endswith("FreeCADCmd.exe"):
            return [str(console)]
        if pattern.endswith("FreeCAD.exe"):
            return [str(gui)]
        return []

    monkeypatch.setattr(
        backend, "glob", SimpleNamespace(glob=machine_glob, escape=glob.escape)
    )
    expected = gui if gui_required else console
    assert backend.find_freecad(gui_required=gui_required) == str(expected.resolve())


@pytest.mark.parametrize("root_name", ["ProgramFiles", "ProgramFiles(x86)"])
def test_machine_installation_uses_configured_program_files(
    windows_installs, root_name
):
    binary = _binary(windows_installs[root_name], "FreeCADCmd.exe")
    assert backend.find_freecad() == str(binary.resolve())


@pytest.mark.parametrize("gui_required", [False, True])
def test_wow64_finds_native_program_files(windows_installs, monkeypatch, gui_required):
    native = windows_installs["ProgramFiles"]
    x86 = windows_installs["ProgramFiles(x86)"]
    monkeypatch.setenv("ProgramFiles", str(x86))
    monkeypatch.setenv("ProgramW6432", str(native))
    console = _binary(native, "FreeCADCmd.exe")
    gui = _binary(native, "FreeCAD.exe")
    expected = gui if gui_required else console
    assert backend.find_freecad(gui_required=gui_required) == str(expected.resolve())


def test_wow64_prefers_native_installation(windows_installs, monkeypatch):
    native = windows_installs["ProgramFiles"]
    x86 = windows_installs["ProgramFiles(x86)"]
    monkeypatch.setenv("ProgramFiles", str(x86))
    monkeypatch.setenv("ProgramW6432", str(native))
    expected = _binary(native, "FreeCADCmd.exe")
    _binary(x86, "FreeCADCmd.exe")
    assert backend.find_freecad() == str(expected.resolve())


def test_wow64_falls_back_to_x86_installation(windows_installs, monkeypatch):
    native = windows_installs["ProgramFiles"]
    x86 = windows_installs["ProgramFiles(x86)"]
    monkeypatch.setenv("ProgramFiles", str(x86))
    monkeypatch.setenv("ProgramW6432", str(native))
    expected = _binary(x86, "FreeCADCmd.exe")
    assert backend.find_freecad() == str(expected.resolve())


@pytest.mark.parametrize("gui_required", [False, True])
def test_explicit_override_keeps_priority(
    windows_installs, tmp_path, monkeypatch, gui_required
):
    override = _binary(tmp_path / "explicit", "FreeCADCmd.exe")
    _binary(windows_installs["LOCALAPPDATA"] / "Programs", "FreeCAD.exe")
    monkeypatch.setenv("FREECAD_PATH", str(override))
    assert backend.find_freecad(gui_required=gui_required) == str(override.resolve())


@pytest.mark.parametrize("gui_required", [False, True])
def test_path_keeps_priority(windows_installs, tmp_path, monkeypatch, gui_required):
    binary = _binary(tmp_path / "path", "FreeCAD.exe")
    _binary(windows_installs["LOCALAPPDATA"] / "Programs", "FreeCADCmd.exe")
    monkeypatch.setattr(backend.shutil, "which", lambda _: str(binary))
    assert backend.find_freecad(gui_required=gui_required) == str(binary.resolve())


def test_directory_named_like_an_executable_is_ignored(windows_installs):
    root = windows_installs["LOCALAPPDATA"] / "Programs"
    gui = _binary(root, "FreeCAD.exe")
    (gui.parent / "FreeCADCmd.exe").mkdir()
    assert backend.find_freecad() == str(gui.resolve())


def test_missing_local_appdata_does_not_search_the_working_directory(
    windows_installs, tmp_path, monkeypatch
):
    monkeypatch.delenv("LOCALAPPDATA")
    monkeypatch.chdir(tmp_path)
    _binary(tmp_path / "Programs", "FreeCADCmd.exe")
    with pytest.raises(RuntimeError, match="FreeCAD console executable"):
        backend.find_freecad()


def test_missing_installation_reports_installation_instructions(windows_installs):
    with pytest.raises(RuntimeError, match="Install FreeCAD"):
        backend.find_freecad()
