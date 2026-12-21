import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cli_anything.mubu import mubu_cli
from cli_anything.mubu.mubu_cli import (
    decode_session_state_bytes,
    dispatch,
    expand_repl_aliases_with_state,
    load_session_state,
    repl_help_text,
    session_state_dir,
)
from mubu_probe import (
    DEFAULT_BACKUP_ROOT,
    DEFAULT_STORAGE_ROOT,
    build_folder_indexes,
    choose_current_daily_document,
    load_document_metas,
    load_folders,
)


REPO_ROOT = Path(__file__).resolve().parents[4]
SAMPLE_DOC_REF = "workspace/reference docs/sample-doc"
SAMPLE_NODE_ID = "node-sample-1"
HAS_LOCAL_DATA = DEFAULT_BACKUP_ROOT.is_dir() and DEFAULT_STORAGE_ROOT.is_dir()


def detect_daily_folder_ref() -> str | None:
    if not HAS_LOCAL_DATA:
        return None

    metas = load_document_metas(DEFAULT_STORAGE_ROOT)
    folders = load_folders(DEFAULT_STORAGE_ROOT)
    _, folder_paths = build_folder_indexes(folders)
    docs_by_folder: dict[str, list[dict[str, object]]] = {}
    for meta in metas:
        folder_id = meta.get("folder_id")
        if isinstance(folder_id, str):
            docs_by_folder.setdefault(folder_id, []).append(meta)

    best_path: str | None = None
    best_score = -1
    for folder in folders:
        folder_id = folder.get("folder_id")
        if not isinstance(folder_id, str):
            continue
        _, candidates = choose_current_daily_document(docs_by_folder.get(folder_id, []))
        if not candidates:
            continue
        folder_path = folder_paths.get(folder_id, "")
        if not folder_path:
            continue
        score = max(
            max(item.get("updated_at") or 0, item.get("created_at") or 0)
            for item in candidates
        )
        if score > best_score:
            best_score = score
            best_path = folder_path
    return best_path


DETECTED_DAILY_FOLDER_REF = detect_daily_folder_ref()
HAS_DAILY_FOLDER = HAS_LOCAL_DATA and DETECTED_DAILY_FOLDER_REF is not None


def resolve_cli() -> list[str]:
    installed = shutil.which("cli-anything-mubu")
    if installed:
        return [installed]
    return [sys.executable, "-m", "cli_anything.mubu"]


class CliEntrypointTests(unittest.TestCase):
    CLI_BASE = resolve_cli()

    def run_cli(self, args, input_text=None, extra_env=None):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            self.CLI_BASE + args,
            input=input_text,
            capture_output=True,
            text=True,
            env=env,
        )

    def test_help_renders_root_commands(self):
        result = self.run_cli(["--help"])
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("discover", result.stdout)
        self.assertIn("inspect", result.stdout)
        self.assertIn("mutate", result.stdout)
        self.assertIn("session", result.stdout)
        self.assertIn("daily-current", result.stdout)
        self.assertIn("create-child", result.stdout)
        self.assertIn("delete-node", result.stdout)

    def test_dispatch_uses_public_prog_name_when_requested(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            result = dispatch(["--help"], prog_name="mubu-cli")
        self.assertEqual(result, 0)
        self.assertIn("Usage: mubu-cli", stdout.getvalue())

    def test_dispatch_uses_compat_prog_name_when_requested(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            result = dispatch(["--help"], prog_name="cli-anything-mubu")
        self.assertEqual(result, 0)
        self.assertIn("Usage: cli-anything-mubu", stdout.getvalue())

    def test_repl_help_renders(self):
        result = self.run_cli(["repl", "--help"])
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("Interactive REPL", result.stdout)
        self.assertIn("use-node", result.stdout)

    def test_repl_help_text_supports_public_brand(self):
        self.assertIn("mubu-cli", repl_help_text("mubu-cli"))

    def test_session_state_dir_defaults_to_public_brand_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            home = Path(tmpdir)
            with (
                mock.patch.dict(os.environ, {}, clear=False),
                mock.patch("cli_anything.mubu.mubu_cli.Path.home", return_value=home),
            ):
                self.assertEqual(session_state_dir(), home / ".config" / "mubu-cli")

    def test_session_state_dir_falls_back_to_legacy_path_when_only_legacy_exists(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            home = Path(tmpdir)
            legacy = home / ".config" / "cli-anything-mubu"
            legacy.mkdir(parents=True)
            with (
                mock.patch.dict(os.environ, {}, clear=False),
                mock.patch("cli_anything.mubu.mubu_cli.Path.home", return_value=home),
            ):
                self.assertEqual(session_state_dir(), legacy)

    def test_default_entrypoint_starts_repl_and_can_exit(self):
        result = self.run_cli([], input_text="exit\n")
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("Mubu REPL", result.stdout)

    def test_default_entrypoint_banner_includes_skill_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = self.run_cli(
                [],
                input_text="exit\n",
                extra_env={"CLI_ANYTHING_MUBU_STATE_DIR": tmpdir},
            )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("Skill:", result.stdout)
        self.assertIn(
            str(REPO_ROOT / "agent-harness" / "cli_anything" / "mubu" / "skills" / "SKILL.md"),
            result.stdout,
        )

    def test_repl_can_store_current_doc_reference(self):
        result = self.run_cli(
            [],
            input_text=f"use-doc '{SAMPLE_DOC_REF}'\ncurrent-doc\nexit\n",
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn(f"Current doc: {SAMPLE_DOC_REF}", result.stdout)

    def test_repl_can_store_current_node_reference(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = self.run_cli(
                [],
                input_text=f"use-node {SAMPLE_NODE_ID}\ncurrent-node\nexit\n",
                extra_env={"CLI_ANYTHING_MUBU_STATE_DIR": tmpdir},
            )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn(f"Current node: {SAMPLE_NODE_ID}", result.stdout)

    def test_repl_persists_current_doc_between_processes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            env = {"CLI_ANYTHING_MUBU_STATE_DIR": tmpdir}

            first = self.run_cli(
                [],
                input_text=f"use-doc '{SAMPLE_DOC_REF}'\nexit\n",
                extra_env=env,
            )
            self.assertEqual(first.returncode, 0, msg=first.stderr)

            second = self.run_cli(
                [],
                input_text="current-doc\nexit\n",
                extra_env=env,
            )
            self.assertEqual(second.returncode, 0, msg=second.stderr)
            self.assertIn(f"Current doc: {SAMPLE_DOC_REF}", second.stdout)

    def test_repl_persists_current_node_between_processes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            env = {"CLI_ANYTHING_MUBU_STATE_DIR": tmpdir}

            first = self.run_cli(
                [],
                input_text=f"use-node {SAMPLE_NODE_ID}\nexit\n",
                extra_env=env,
            )
            self.assertEqual(first.returncode, 0, msg=first.stderr)

            second = self.run_cli(
                [],
                input_text="current-node\nexit\n",
                extra_env=env,
            )
            self.assertEqual(second.returncode, 0, msg=second.stderr)
            self.assertIn(f"Current node: {SAMPLE_NODE_ID}", second.stdout)

    def test_repl_aliases_expand_current_doc_and_node(self):
        expanded = expand_repl_aliases_with_state(
            ["delete-node", "@doc", "--node-id", "@node", "--from", "@current"],
            {"current_doc": SAMPLE_DOC_REF, "current_node": SAMPLE_NODE_ID},
        )
        self.assertEqual(
            expanded,
            ["delete-node", SAMPLE_DOC_REF, "--node-id", SAMPLE_NODE_ID, "--from", SAMPLE_DOC_REF],
        )

    def test_repl_clear_doc_persists_between_processes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            env = {"CLI_ANYTHING_MUBU_STATE_DIR": tmpdir}

            self.run_cli(
                [],
                input_text=f"use-doc '{SAMPLE_DOC_REF}'\nexit\n",
                extra_env=env,
            )

            cleared = self.run_cli(
                [],
                input_text="clear-doc\nexit\n",
                extra_env=env,
            )
            self.assertEqual(cleared.returncode, 0, msg=cleared.stderr)

            final = self.run_cli(
                [],
                input_text="current-doc\nexit\n",
                extra_env=env,
            )
            self.assertEqual(final.returncode, 0, msg=final.stderr)
            self.assertIn("Current doc: <unset>", final.stdout)

    def test_repl_clear_node_persists_between_processes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            env = {"CLI_ANYTHING_MUBU_STATE_DIR": tmpdir}

            self.run_cli(
                [],
                input_text=f"use-node {SAMPLE_NODE_ID}\nexit\n",
                extra_env=env,
            )

            cleared = self.run_cli(
                [],
                input_text="clear-node\nexit\n",
                extra_env=env,
            )
            self.assertEqual(cleared.returncode, 0, msg=cleared.stderr)

            final = self.run_cli(
                [],
                input_text="current-node\nexit\n",
                extra_env=env,
            )
            self.assertEqual(final.returncode, 0, msg=final.stderr)
            self.assertIn("Current node: <unset>", final.stdout)

    @unittest.skipUnless(HAS_DAILY_FOLDER, "Mubu local data or daily folder not found")
    def test_grouped_discover_daily_current_supports_global_json_flag(self):
        missing = self.run_cli(["--json", "discover", "daily-current"])
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("MUBU_DAILY_FOLDER", missing.stderr)

        result = self.run_cli(
            ["--json", "discover", "daily-current"],
            extra_env={"MUBU_DAILY_FOLDER": DETECTED_DAILY_FOLDER_REF},
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn('"doc_path"', result.stdout)

    def test_session_status_reports_json_state(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            env = {"CLI_ANYTHING_MUBU_STATE_DIR": tmpdir}
            self.run_cli(
                ["session", "use-doc", SAMPLE_DOC_REF],
                extra_env=env,
            )
            self.run_cli(
                ["session", "use-node", SAMPLE_NODE_ID],
                extra_env=env,
            )
            result = self.run_cli(
                ["session", "status", "--json"],
                extra_env=env,
            )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn(f'"current_doc": "{SAMPLE_DOC_REF}"', result.stdout)
        self.assertIn(f'"current_node": "{SAMPLE_NODE_ID}"', result.stdout)


class SessionStateEncodingTests(unittest.TestCase):
    """Synthetic session fixtures for the legacy-encoding migration fix.

    Only synthetic strings are used here; no real Mubu data or service is
    involved. Fixtures pin an explicit legacy codec (and mock the helper
    that selects it) so they do not depend on the host ANSI code page,
    which may not be able to encode the Chinese payload at all.
    """

    LEGACY_CODEC = "gbk"
    PAYLOAD = {
        "current_doc": "31sC3BzMP80",
        "current_node": None,
        "command_history": ["use-doc 31sC3BzMP80 环境验证"],
    }

    def test_decode_session_state_bytes_prefers_utf8(self):
        data, encoding = decode_session_state_bytes(json.dumps(self.PAYLOAD, ensure_ascii=False).encode("utf-8"))
        self.assertEqual(encoding, "utf-8")
        self.assertEqual(data, self.PAYLOAD)

    def test_decode_session_state_bytes_recovers_legacy_encoding(self):
        raw = json.dumps(self.PAYLOAD, ensure_ascii=False).encode(self.LEGACY_CODEC)
        with mock.patch.object(mubu_cli, "legacy_session_encoding", return_value=self.LEGACY_CODEC):
            data, encoding = decode_session_state_bytes(raw)
        self.assertEqual(encoding, self.LEGACY_CODEC)
        self.assertEqual(data, self.PAYLOAD)

    def test_decode_session_state_bytes_garbage_returns_none(self):
        data, encoding = decode_session_state_bytes(b"\xff\xfe not-json \xa0\xa1")
        self.assertIsNone(data)
        self.assertIsNone(encoding)

    def test_load_session_state_migrates_legacy_file_to_utf8(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            raw = json.dumps(self.PAYLOAD, ensure_ascii=False).encode(self.LEGACY_CODEC)
            (state_dir / "session.json").write_bytes(raw)
            with mock.patch.dict(os.environ, {"CLI_ANYTHING_MUBU_STATE_DIR": str(state_dir)}), \
                    mock.patch.object(mubu_cli, "legacy_session_encoding", return_value=self.LEGACY_CODEC):
                data = load_session_state()
                self.assertEqual(data["current_doc"], "31sC3BzMP80")
                self.assertEqual(data["command_history"], ["use-doc 31sC3BzMP80 环境验证"])
                migrated = json.loads((state_dir / "session.json").read_text(encoding="utf-8"))
                self.assertEqual(migrated["command_history"], ["use-doc 31sC3BzMP80 环境验证"])

    def test_load_session_state_keeps_utf8_file_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            raw = json.dumps(self.PAYLOAD, ensure_ascii=False).encode("utf-8")
            target = state_dir / "session.json"
            target.write_bytes(raw)
            with mock.patch.dict(os.environ, {"CLI_ANYTHING_MUBU_STATE_DIR": str(state_dir)}):
                data = load_session_state()
                self.assertEqual(data["command_history"], ["use-doc 31sC3BzMP80 环境验证"])
                self.assertEqual(target.read_bytes(), raw)


if __name__ == "__main__":
    unittest.main()
