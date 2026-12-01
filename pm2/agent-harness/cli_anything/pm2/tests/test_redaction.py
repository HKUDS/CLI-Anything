"""Unit tests for PM2 environment redaction.

PM2 embeds the full process environment in ``jlist`` / ``describe`` output.
These tests lock in that sensitive values are masked before they reach any
output path, while non-secret environment values stay readable.
"""

import json
from unittest.mock import patch

import pytest

from cli_anything.pm2.utils.redaction import (
    MASKED_VALUE,
    is_sensitive_key,
    mask_value,
    redact_mapping,
    redact_process_env,
    redact_processes,
)


# ===========================================================================
# Fixtures
# ===========================================================================

# A representative PM2 payload carrying a realistic mix of secret and
# non-secret environment variables.
FAKE_JLIST_WITH_ENV = json.dumps([
    {
        "pm_id": 0,
        "name": "seaclip-dev",
        "pid": 12345,
        "monit": {"cpu": 2.5, "memory": 52428800},
        "pm2_env": {
            "status": "online",
            "restart_time": 3,
            "pm_uptime": 1700000000000,
            "pm_exec_path": "/app/index.js",
            "pm_cwd": "/app",
            "env": {
                "NODE_ENV": "production",
                "PORT": "3000",
                "PATH": "/usr/bin:/bin",
                "HOME": "/root",
                "S_PW": "super-secret-password",
                "ALTARE_SANDBOX_PW": "sandbox-password-value",
                "ALTARE_TOKEN": "a5f2b421-1abb-4b79-988b-000000000000",
                "CLOAKBROWSER_LICENSE_KEY": "cb_ba2449d553474024bd01b",
                "CUSTOM_API_KEY": "tp-czfjocpkzwe3xn5jq9zsu",
                "ARK_API_KEY": "ark-2b791f0c-a1ce-42f7-8",
                "CLOUDFLARE_API_TOKEN": "cfut_0dHdl5kjrNHDvTDntQE",
                "AWS_SECRET_ACCESS_KEY": "wJalrXUtnFEMI/K7MDENG",
                "GITHUB_TOKEN": "ghp_16C7e42F292c6912E7710c838347Ae178B4a",
                "DATABASE_PASSWORD": "hunter2",
                "SESSION_SECRET": "shhh",
                "HERMES_REDACT_SECRETS": "true",
            },
        },
    }
])


# ===========================================================================
# 1. is_sensitive_key
# ===========================================================================

class TestIsSensitiveKey:
    """Tests for sensitive environment variable name detection."""

    @pytest.mark.parametrize("key", [
        "S_PW",
        "ALTARE_SANDBOX_PW",
        "ALTARE_TOKEN",
        "CLOAKBROWSER_LICENSE_KEY",
        "CUSTOM_API_KEY",
        "ARK_API_KEY",
        "CLOUDFLARE_API_TOKEN",
        "AWS_SECRET_ACCESS_KEY",
        "GITHUB_TOKEN",
        "DATABASE_PASSWORD",
        "SESSION_SECRET",
        "TOKEN",
        "API_KEY",
        "apiKey",
        "apikey",
        "private_key",
        "PRIVATEKEY",
        "access_token",
        "AUTHORIZATION",
        "cookie",
        "credential",
        "passphrase",
    ])
    def test_sensitive_keys_detected(self, key):
        assert is_sensitive_key(key) is True

    @pytest.mark.parametrize("key", [
        "NODE_ENV",
        "PORT",
        "PATH",
        "HOME",
        "LANG",
        "USER",
        "PWD",
        "SHELL",
        "TERM",
        "HOSTNAME",
        "NODE_VERSION",
        "HERMES_REDACT_SECRETS",
    ])
    def test_harmless_keys_not_flagged(self, key):
        assert is_sensitive_key(key) is False

    def test_key_check_is_case_insensitive(self):
        assert is_sensitive_key("Api_Key") is True
        assert is_sensitive_key("NODE_ENV") is False


# ===========================================================================
# 2. mask_value
# ===========================================================================

class TestMaskValue:
    """Tests for single value masking."""

    def test_string_is_masked(self):
        assert mask_value("hunter2") == MASKED_VALUE

    def test_empty_string_untouched(self):
        assert mask_value("") == ""

    def test_none_untouched(self):
        assert mask_value(None) is None

    def test_non_string_is_masked(self):
        assert mask_value(12345) == MASKED_VALUE


# ===========================================================================
# 3. redact_mapping
# ===========================================================================

class TestRedactMapping:
    """Tests for recursive mapping redaction."""

    def test_secret_values_masked(self):
        out = redact_mapping({"S_PW": "hunter2", "NODE_ENV": "production"})
        assert out["S_PW"] == MASKED_VALUE
        assert out["NODE_ENV"] == "production"

    def test_nested_dict_masked(self):
        out = redact_mapping({"outer": {"API_KEY": "abc123", "safe": "keep"}})
        assert out["outer"]["API_KEY"] == MASKED_VALUE
        assert out["outer"]["safe"] == "keep"

    def test_nested_list_masked(self):
        out = redact_mapping({"items": [{"TOKEN": "t1"}, {"TOKEN": "t2"}]})
        assert out["items"][0]["TOKEN"] == MASKED_VALUE
        assert out["items"][1]["TOKEN"] == MASKED_VALUE

    def test_input_not_mutated(self):
        original = {"S_PW": "hunter2"}
        redact_mapping(original)
        assert original["S_PW"] == "hunter2"


# ===========================================================================
# 4. redact_process_env
# ===========================================================================

class TestRedactProcessEnv:
    """Tests for PM2 process record redaction."""

    def test_env_secrets_masked(self):
        proc = json.loads(FAKE_JLIST_WITH_ENV)[0]
        out = redact_process_env(proc)
        env = out["pm2_env"]["env"]
        assert env["S_PW"] == MASKED_VALUE
        assert env["ALTARE_TOKEN"] == MASKED_VALUE
        assert env["CUSTOM_API_KEY"] == MASKED_VALUE
        assert env["AWS_SECRET_ACCESS_KEY"] == MASKED_VALUE
        assert env["GITHUB_TOKEN"] == MASKED_VALUE
        assert env["DATABASE_PASSWORD"] == MASKED_VALUE

    def test_non_secret_env_preserved(self):
        proc = json.loads(FAKE_JLIST_WITH_ENV)[0]
        out = redact_process_env(proc)
        env = out["pm2_env"]["env"]
        assert env["NODE_ENV"] == "production"
        assert env["PORT"] == "3000"
        assert env["PATH"] == "/usr/bin:/bin"

    def test_original_not_mutated(self):
        proc = json.loads(FAKE_JLIST_WITH_ENV)[0]
        redact_process_env(proc)
        assert proc["pm2_env"]["env"]["S_PW"] == "super-secret-password"

    def test_flattened_env_on_pm2_env_masked(self):
        """PM2 also flattens env vars onto pm2_env itself, not only under env."""
        proc = json.loads(FAKE_JLIST_WITH_ENV)[0]
        proc["pm2_env"]["S_PW"] = "super-secret-password"
        proc["pm2_env"]["MY_TEST_API_KEY"] = "FAKE_SECRET_abc123"
        proc["pm2_env"]["NODE_ENV"] = "production"
        out = redact_process_env(proc)
        blob = json.dumps(out)
        assert out["pm2_env"]["S_PW"] == MASKED_VALUE
        assert out["pm2_env"]["MY_TEST_API_KEY"] == MASKED_VALUE
        assert out["pm2_env"]["NODE_ENV"] == "production"
        assert "super-secret-password" not in blob
        assert "FAKE_SECRET_abc123" not in blob

    def test_no_secret_string_survives_redaction(self):
        proc = json.loads(FAKE_JLIST_WITH_ENV)[0]
        blob = json.dumps(redact_process_env(proc))
        for secret in ("super-secret-password", "sandbox-password-value",
                       "tp-czfjocpkzwe3xn5jq9zsu", "ark-2b791f0c-a1ce-42f7-8",
                       "ghp_16C7e42F292c6912E7710c838347Ae178B4a"):
            assert secret not in blob

    def test_process_without_env_unchanged(self):
        proc = {"pm_id": 0, "name": "x", "pm2_env": {"status": "online"}}
        out = redact_process_env(proc)
        assert out["pm2_env"]["status"] == "online"

    def test_non_dict_input_passthrough(self):
        assert redact_process_env("not-a-dict") == "not-a-dict"


# ===========================================================================
# 5. redact_processes
# ===========================================================================

class TestRedactProcesses:
    """Tests for PM2 jlist payload redaction."""

    def test_list_payload_redacted(self):
        procs = json.loads(FAKE_JLIST_WITH_ENV)
        out = redact_processes(procs)
        assert isinstance(out, list)
        assert len(out) == 1
        assert out[0]["pm2_env"]["env"]["S_PW"] == MASKED_VALUE

    def test_no_secret_in_serialized_payload(self):
        procs = json.loads(FAKE_JLIST_WITH_ENV)
        blob = json.dumps(redact_processes(procs))
        assert "super-secret-password" not in blob
        assert "cb_ba2449d553474024bd01b" not in blob

    def test_single_dict_passthrough(self):
        proc = json.loads(FAKE_JLIST_WITH_ENV)[0]
        out = redact_processes(proc)
        assert out["pm2_env"]["env"]["S_PW"] == MASKED_VALUE


# ===========================================================================
# 6. CLI-level integration -- the reported leak
# ===========================================================================

class TestCLILeakRegression:
    """Regression tests for the reported credential leak in --json output."""

    @patch("cli_anything.pm2.core.processes.pm2_jlist")
    def test_process_list_json_masks_secrets(self, mock_jlist):
        """`--json process list` must not leak environment secrets."""
        mock_jlist.return_value = json.loads(FAKE_JLIST_WITH_ENV)
        from cli_anything.pm2.core.processes import list_processes
        result = list_processes(as_json=True)
        blob = json.dumps(result)
        assert "super-secret-password" not in blob
        assert "sandbox-password-value" not in blob
        assert "tp-czfjocpkzwe3xn5jq9zsu" not in blob
        assert "ghp_16C7e42F292c6912E7710c838347Ae178B4a" not in blob
        assert result[0]["pm2_env"]["env"]["NODE_ENV"] == "production"

    @patch("cli_anything.pm2.core.processes.pm2_describe")
    def test_process_describe_json_masks_secrets(self, mock_desc):
        """`--json process describe` must not leak environment secrets."""
        mock_desc.return_value = json.loads(FAKE_JLIST_WITH_ENV)[0]
        from cli_anything.pm2.core.processes import describe_process
        result = describe_process("seaclip-dev", as_json=True)
        blob = json.dumps(result)
        assert "super-secret-password" not in blob
        assert result["pm2_env"]["env"]["NODE_ENV"] == "production"

    @patch("cli_anything.pm2.core.processes.pm2_describe")
    def test_process_describe_human_mode_unchanged(self, mock_desc):
        """Human-readable describe output keeps its existing shape."""
        mock_desc.return_value = json.loads(FAKE_JLIST_WITH_ENV)[0]
        from cli_anything.pm2.core.processes import describe_process
        result = describe_process("seaclip-dev", as_json=False)
        assert result["Name"] == "seaclip-dev"
        assert result["Status"] == "online"

    @patch("cli_anything.pm2.core.processes.pm2_jlist")
    def test_process_list_human_mode_unchanged(self, mock_jlist):
        """Human-readable list output keeps its existing shape."""
        mock_jlist.return_value = json.loads(FAKE_JLIST_WITH_ENV)
        from cli_anything.pm2.core.processes import list_processes
        result = list_processes(as_json=False)
        assert result[0]["name"] == "seaclip-dev"
        assert result[0]["status"] == "online"
