"""Exercise the Rovo CLI installer without touching the user's home."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def install(home: Path, checkout: Path = ROOT):
    script = checkout / "rovo-skill/scripts/install.py"
    return subprocess.run(
        [sys.executable, str(script)],
        cwd=home,
        env={**os.environ, "HOME": str(home), "USERPROFILE": str(home)},
        check=False,
        capture_output=True,
        text=True,
    )


def test_install_and_preserve_local_edits(tmp_path):
    home = tmp_path / "Rovo user"
    home.mkdir()
    legacy = home / ".rovodev/skills/cli-anything/SKILL.md"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("legacy")
    result = install(home)
    assert result.returncode == 0, result.stderr
    skill = home / ".rovo/skills/cli-anything"
    entry = skill / "SKILL.md"
    assert entry.read_bytes() == (ROOT / "rovo-skill/SKILL.md").read_bytes()
    assert entry.read_text(encoding="utf-8").startswith("---\nname: cli-anything\n")
    for resource in [
        "cli-anything-plugin/HARNESS.md",
        "cli-anything-plugin/repl_skin.py",
        "cli-anything-plugin/preview_bundle.py",
        "cli-anything-plugin/skill_generator.py",
        "cli-anything-plugin/templates/SKILL.md.template",
        "docs/PREVIEW_PROTOCOL.md",
    ]:
        assert (skill / resource).read_bytes() == (ROOT / resource).read_bytes()
    for folder in ("commands", "guides"):
        for source in (ROOT / "cli-anything-plugin" / folder).glob("*.md"):
            assert (
                skill / source.relative_to(ROOT)
            ).read_bytes() == source.read_bytes()

    entry.write_text("local edits")
    retry = install(home)
    assert retry.returncode != 0
    assert "Refusing to overwrite" in retry.stderr
    assert entry.read_text() == "local edits"
    assert legacy.read_text() == "legacy"


def test_incomplete_checkout_leaves_no_partial_skill(tmp_path):
    checkout = tmp_path / "checkout"
    shutil.copytree(ROOT / "rovo-skill", checkout / "rovo-skill")
    shutil.copytree(ROOT / "cli-anything-plugin", checkout / "cli-anything-plugin")
    result = install(tmp_path, checkout)  # docs/PREVIEW_PROTOCOL.md is absent
    assert result.returncode != 0
    assert "PREVIEW_PROTOCOL.md" in result.stderr
    assert not list((tmp_path / ".rovo/skills").glob("*"))


def test_dangling_link_is_preserved(tmp_path):
    target = tmp_path / ".rovo/skills/cli-anything"
    target.parent.mkdir(parents=True)
    try:
        target.symlink_to(tmp_path / "missing", target_is_directory=True)
    except OSError:
        import pytest

        pytest.skip("Directory symlinks unavailable")
    assert install(tmp_path).returncode != 0
    assert target.is_symlink()
