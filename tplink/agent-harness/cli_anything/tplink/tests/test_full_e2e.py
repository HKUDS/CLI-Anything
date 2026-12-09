"""Live tests against a real router. READ-ONLY: nothing here changes
router settings. Runs only when a password is available, from
TPLINK_PASSWORD or the saved config (TPLINK_HOST defaults to 192.168.0.1)."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from cli_anything.tplink.utils.tplink_backend import resolve_settings

pytestmark = pytest.mark.skipif(
    not resolve_settings().get("password"),
    reason="No router password (TPLINK_PASSWORD or config) — skipping live router tests",
)


def run(*args):
    proc = subprocess.run(
        [sys.executable, "-m", "cli_anything.tplink", "--json", *args],
        capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return json.loads(proc.stdout)


def test_auth():
    assert run("auth", "test")["ok"] is True


def test_info_has_model():
    assert run("info")["model"]


def test_status():
    s = run("status")
    assert "lan_ipv4_addr" in s


def test_clients_list():
    assert isinstance(run("clients", "list"), list)


def test_wifi_list():
    rows = run("wifi", "list")
    assert any(r["network"] == "host" for r in rows)


def test_wifi_get_masks_password():
    w = run("wifi", "get", "--band", "2g")
    assert w.get("psk_key") in (None, "", "********")
