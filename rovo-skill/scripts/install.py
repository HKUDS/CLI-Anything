"""Install CLI-Anything for the current Rovo CLI user from this checkout."""

import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "cli-anything-plugin"


def install() -> Path:
    skills = Path.home() / ".rovo" / "skills"
    target = skills / "cli-anything"
    if target.exists() or target.is_symlink():
        sys.exit(f"Refusing to overwrite existing skill: {target}")

    skills.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=skills) as staging:
        bundle = Path(staging) / "cli-anything"
        plugin = bundle / PLUGIN.name
        plugin.mkdir(parents=True)
        for name in (
            "HARNESS.md",
            "repl_skin.py",
            "preview_bundle.py",
            "skill_generator.py",
            "LICENSE",
        ):
            shutil.copyfile(PLUGIN / name, plugin / name)
        for folder in ("commands", "guides", "templates"):
            shutil.copytree(PLUGIN / folder, plugin / folder)
        (bundle / "docs").mkdir()
        shutil.copyfile(
            ROOT / "docs/PREVIEW_PROTOCOL.md", bundle / "docs/PREVIEW_PROTOCOL.md"
        )
        shutil.copyfile(ROOT / "rovo-skill/SKILL.md", bundle / "SKILL.md")
        bundle.rename(target)
    return target


if __name__ == "__main__":
    try:
        print(f"Installed CLI-Anything for Rovo CLI at {install()}")
    except OSError as error:
        sys.exit(f"Could not install CLI-Anything from {ROOT}: {error}")
