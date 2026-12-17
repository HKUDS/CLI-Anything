import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import preview_bundle as preview


@pytest.mark.parametrize(
    "invalid",
    [
        b"null",
        b"[]",
        b"\xff",
        {"status": []},
        {"status": "failed"},
        {"summary_path": None},
        {"summary_path": ""},
        {"summary_path": "bad\x00path"},
    ],
)
def test_manifest_search_skips_unreadable_entries(tmp_path, invalid):
    root = tmp_path / "demo" / "render"
    for name in ("001", "002"):
        (root / name).mkdir(parents=True)
    manifest = {
        "protocol_version": preview.PROTOCOL_VERSION,
        "software": "demo",
        "recipe": "render",
        "bundle_kind": "image",
        "cache_key": "test",
        "status": "ok",
    }
    (root / "001" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if isinstance(invalid, dict):
        invalid = json.dumps({**manifest, **invalid}).encode("utf-8")
    (root / "002" / "manifest.json").write_bytes(invalid)

    latest = preview.find_latest_manifest("demo", "render", root_dir=str(tmp_path))
    cached = preview.find_cached_manifest("demo", "render", "image", "test", root_dir=str(tmp_path))
    assert latest == cached
    assert Path(latest["_bundle_dir"]) == root / "001"
