"""Unit tests for cli-anything-tplink. No router needed: a fake client
returns the library's real dataclasses."""
from __future__ import annotations

import json
import os
import stat
from ipaddress import IPv4Address
from unittest.mock import patch

import pytest
from click.testing import CliRunner
from macaddress import EUI48
from tplinkrouterc6u import (
    Connection,
    Device,
    Firmware,
    IPv4DHCPLease,
    IPv4Reservation,
    IPv4Status,
    Status,
    WifiStatus,
)

from cli_anything.tplink.core import router as ops
from cli_anything.tplink.utils import tplink_backend as backend


# ── Fake router ────────────────────────────────────────────────────────


class FakeRouter:
    host = "http://192.168.0.1"

    def __init__(self):
        self.calls = []
        self.logged_out = False

    def get_firmware(self):
        return Firmware("Archer AX20 v1.0", "Archer AX20", "1.1.3 Build 20230404")

    def get_status(self):
        s = Status()
        s._wan_ipv4_addr = IPv4Address("203.0.113.7")
        s._lan_ipv4_addr = IPv4Address("192.168.0.1")
        s._lan_macaddr = EUI48("AA-BB-CC-00-00-01")
        s.cpu_usage = 0.12
        s.mem_usage = 0.43
        s.wifi_2g_enable = True
        s.wifi_5g_enable = True
        s.guest_2g_enable = False
        s.guest_5g_enable = False
        s.clients_total = 3
        s.devices = [
            Device(Connection.HOST_5G, EUI48("11-22-33-44-55-66"), IPv4Address("192.168.0.10"), "laptop",
                   signal=-52),
            Device(Connection.WIRED, EUI48("11-22-33-44-55-77"), IPv4Address("192.168.0.11"), "nas"),
            Device(Connection.GUEST_2G, EUI48("11-22-33-44-55-88"), IPv4Address("192.168.0.12"), "phone"),
        ]
        return s

    def get_ipv4_status(self):
        st = IPv4Status()
        st._wan_ipv4_ipaddr = IPv4Address("203.0.113.7")
        st._wan_ipv4_conntype = "dhcp"
        return st

    def get_wifi(self, conn):
        self.calls.append(("get_wifi", conn))
        return WifiStatus(enable=True, ssid="HomeNet", encryption="psk", psk_key="s3cret", channel=36)

    def set_wifi(self, conn, enable):
        self.calls.append(("set_wifi", conn, enable))

    def get_ipv4_dhcp_leases(self):
        return [IPv4DHCPLease(EUI48("11-22-33-44-55-66"), IPv4Address("192.168.0.10"), "laptop", "1:00:00")]

    def get_ipv4_reservations(self):
        return [IPv4Reservation(EUI48("11-22-33-44-55-77"), IPv4Address("192.168.0.11"), "nas", True)]

    def add_ipv4_reservation(self, mac, ip, comment=""):
        self.calls.append(("add_res", mac, ip, comment))

    def delete_ipv4_reservation(self, mac):
        self.calls.append(("del_res", mac))

    def update_ipv4_reservation(self, mac, ipaddr=None, comment=None, enable=None):
        self.calls.append(("upd_res", mac, ipaddr, comment, enable))
        return IPv4Reservation(EUI48(mac), IPv4Address(ipaddr or "192.168.0.11"), comment or "nas", True)

    forwards = None

    def get_ipv4_port_forwards(self):
        from tplinkrouterc6u import IPv4PortForward
        if self.forwards is None:
            self.forwards = {"webui": ["192.168.0.30", True]}
        return [IPv4PortForward(n, IPv4Address(ip), "8006", "8006", "ALL", en)
                for n, (ip, en) in self.forwards.items()]

    def update_ipv4_port_forward(self, name, ipaddr=None, enable=None):
        self.get_ipv4_port_forwards()
        self.calls.append(("upd_pf", name, ipaddr, enable))
        if not getattr(self, "ignore_writes", False):
            ip, en = self.forwards[name]
            self.forwards[name] = [ipaddr or ip, en if enable is None else enable]

    def reboot(self):
        self.calls.append(("reboot",))

    def logout(self):
        self.logged_out = True


@pytest.fixture
def fake():
    return FakeRouter()


@pytest.fixture
def cfg_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(backend, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(backend, "CONFIG_FILE", tmp_path / "config.json")
    for var in backend.ENV_VARS.values():
        monkeypatch.delenv(var, raising=False)
    return tmp_path


@pytest.fixture
def cli_with(fake, cfg_dir, monkeypatch):
    """CLI whose router sessions use the fake router."""
    from cli_anything.tplink import tplink_cli
    monkeypatch.setattr(backend, "connect", lambda settings: fake)

    def invoke(*args):
        return CliRunner().invoke(tplink_cli.cli, list(args))
    return invoke


# ── Serialization ──────────────────────────────────────────────────────


class TestToDict:
    def test_private_fields_use_public_names(self):
        d = backend.to_dict(Device(Connection.HOST_2G, EUI48("11-22-33-44-55-66"),
                                   IPv4Address("10.0.0.5"), "box"))
        assert d["macaddr"] == "11-22-33-44-55-66"
        assert d["ipaddr"] == "10.0.0.5"
        assert d["type"] == "host_2g"
        assert "_macaddr" not in d

    def test_none_address_stays_none(self):
        d = backend.to_dict(Status())
        assert d["wan_ipv4_addr"] is None

    def test_json_serializable(self, fake):
        json.dumps(backend.to_dict(fake.get_status()))


# ── Settings ───────────────────────────────────────────────────────────


class TestSettings:
    def test_defaults(self, cfg_dir):
        s = backend.resolve_settings()
        assert s["host"] == "192.168.0.1"
        assert s["username"] == "admin"
        assert s["client"] == "auto"
        assert "password" not in s

    def test_precedence(self, cfg_dir, monkeypatch):
        backend.save_config({"host": "10.0.0.1", "password": "cfg"})
        monkeypatch.setenv("TPLINK_PASSWORD", "env")
        s = backend.resolve_settings({"host": "10.9.9.9", "password": None})
        assert s["host"] == "10.9.9.9"
        assert s["password"] == "env"

    def test_config_file_is_private(self, cfg_dir):
        backend.save_config({"password": "x"})
        mode = stat.S_IMODE(os.stat(cfg_dir / "config.json").st_mode)
        assert mode == 0o600

    def test_coerce(self):
        assert backend.coerce_config_value("timeout", "10") == 10
        assert backend.coerce_config_value("verify_ssl", "no") is False
        with pytest.raises(ValueError):
            backend.coerce_config_value("bogus", "1")

    def test_redact(self):
        assert backend.redact({"password": "x"})["password"] == "********"

    def test_missing_password(self, cfg_dir):
        with pytest.raises(RuntimeError, match="TPLINK_PASSWORD"):
            backend.connect(backend.resolve_settings())

    def test_unknown_client(self, cfg_dir):
        with pytest.raises(RuntimeError, match="Unknown client"):
            backend.connect(backend.resolve_settings({"password": "x", "client": "Nope"}))


class TestProbe:
    def test_candidates(self):
        assert backend.candidate_clients({"client_name": "TplinkRouter"}) == ["TplinkRouter"]
        amb = {"client_name": None, "evidence": "512-bit auth key is ambiguous between SG and AX72"}
        assert backend.candidate_clients(amb) == ["TplinkRouterSG", "TplinkRouterAX72"]
        assert backend.candidate_clients({"client_name": None, "evidence": "?"}) == []

    def test_candidates_classic_key_first(self):
        # Archer AX20 (AX1800): 512-bit auth key + 1024-bit password key.
        amb = {"client_name": None, "password_key_bits": 1024,
               "evidence": "512-bit auth key is ambiguous between SG and AX72"}
        assert backend.candidate_clients(amb) == ["TplinkRouter", "TplinkRouterSG", "TplinkRouterAX72"]
        assert backend.candidate_clients({"client_name": None, "password_key_bits": 2048,
                                          "evidence": ""}) == ["TplinkRouterV1_11"]

    def test_explicit_client_single_attempt(self, cfg_dir, monkeypatch):
        import tplinkrouterc6u
        seen = {}

        def fake_authorize(self):
            seen["retry"] = self._retry_login_on_403
        monkeypatch.setattr(tplinkrouterc6u.TplinkRouter, "authorize", fake_authorize)
        backend.connect(backend.resolve_settings({"password": "x", "client": "TplinkRouter"}))
        assert seen["retry"] is False

    def test_probe_stops_at_first_success(self, fake, monkeypatch):
        attempts = []

        def connect(settings):
            attempts.append(settings["client"])
            if settings["client"] == "TplinkRouterSG":
                raise RuntimeError("Login failed")
            return fake
        monkeypatch.setattr(backend, "connect", connect)
        r = backend.probe({"password": "x"}, ["TplinkRouterSG", "TplinkRouterAX72", "Third"])
        assert r["client_name"] == "TplinkRouterAX72"
        assert r["model"] == "Archer AX20"
        assert attempts == ["TplinkRouterSG", "TplinkRouterAX72"]
        assert fake.logged_out

    def test_probe_all_fail(self, monkeypatch):
        def connect(settings):
            raise RuntimeError("Login failed")
        monkeypatch.setattr(backend, "connect", connect)
        with pytest.raises(RuntimeError, match="No candidate"):
            backend.probe({"password": "x"}, ["A", "B"])

    def test_probe_missing_password_tries_nothing(self, monkeypatch):
        attempts = []
        monkeypatch.setattr(backend, "connect", lambda s: attempts.append(s))
        with pytest.raises(RuntimeError, match="password not set"):
            backend.probe({}, ["A", "B"])
        assert attempts == []

    def test_probe_no_candidates(self):
        with pytest.raises(RuntimeError, match="could not be narrowed"):
            backend.probe({"password": "x"}, [])

    def test_detect_cli_save(self, cli_with, fake, cfg_dir, monkeypatch):
        monkeypatch.setattr(backend, "detect", lambda *a, **k: {
            "host": "192.168.0.1", "client_name": None, "confidence": "unknown",
            "evidence": "512-bit auth key is ambiguous between SG and AX72"})
        from cli_anything.tplink import tplink_cli
        monkeypatch.setattr(tplink_cli, "backend_detect", backend.detect)
        r = cli_with("--json", "--password", "x", "detect", "--login", "--save")
        assert r.exit_code == 0, r.output
        assert json.loads(r.output)["client_name"] == "TplinkRouterSG"
        assert backend.load_config()["client"] == "TplinkRouterSG"


class TestSession:
    def test_logs_out_on_success(self, fake, monkeypatch):
        monkeypatch.setattr(backend, "connect", lambda s: fake)
        with backend.router_session({}) as r:
            r.get_firmware()
        assert fake.logged_out

    def test_logs_out_on_error_and_wraps(self, fake, monkeypatch):
        monkeypatch.setattr(backend, "connect", lambda s: fake)
        with pytest.raises(RuntimeError, match="Router request failed"):
            with backend.router_session({}):
                raise KeyError("boom")
        assert fake.logged_out


# ── Core ops ───────────────────────────────────────────────────────────


class TestOps:
    def test_connection_mapping(self):
        assert ops.connection_for("host", "2g") is Connection.HOST_2G
        assert ops.connection_for("guest", "5g") is Connection.GUEST_5G
        assert ops.connection_for("host", "5g2") is Connection.HOST_5G_2
        with pytest.raises(ValueError):
            ops.connection_for("iot", "2g")

    def test_info(self, fake):
        i = ops.info(fake)
        assert i["model"] == "Archer AX20"
        assert i["client"] == "FakeRouter"

    def test_status_drops_nulls_and_devices(self, fake):
        s = ops.status(fake)
        assert s["wan_ipv4_addr"] == "203.0.113.7"
        assert "devices" not in s
        assert "wifi_6g_enable" not in s
        assert "devices" in ops.status(fake, include_devices=True)

    @pytest.mark.parametrize("kind,names", [
        ("all", {"laptop", "nas", "phone"}),
        ("wifi", {"laptop"}),
        ("wired", {"nas"}),
        ("guest", {"phone"}),
    ])
    def test_clients_filter(self, fake, kind, names):
        assert {c["hostname"] for c in ops.clients(fake, kind)} == names

    def test_wifi_get_masks_password(self, fake):
        w = ops.wifi_get(fake, "host", "5g")
        assert w["psk_key"] == "********"
        assert ops.wifi_get(fake, "host", "5g", show_password=True)["psk_key"] == "s3cret"

    def test_wifi_overview(self, fake):
        rows = ops.wifi_overview(fake)
        assert {"network": "guest", "band": "2g", "enabled": False} in rows
        assert len(rows) == 4

    def test_wifi_set(self, fake):
        ops.wifi_set(fake, "guest", "5g", False)
        assert fake.calls[-1] == ("set_wifi", Connection.GUEST_5G, False)

    def test_unsupported_method(self, fake):
        with pytest.raises(RuntimeError, match="does not support"):
            ops.blocked_devices(fake)

    def test_reservation_update(self, fake):
        r = ops.reservation_update(fake, "11-22-33-44-55-AA", ip="192.168.0.50")
        assert r["ipaddr"] == "192.168.0.50" and r["updated"]
        with pytest.raises(ValueError):
            ops.reservation_update(fake, "11-22-33-44-55-AA")

    def test_port_forward_update_verified(self, fake):
        r = ops.port_forward_update(fake, "webui", ip="192.168.0.20")
        assert r["ipaddr"] == "192.168.0.20"
        assert ops.port_forward_update(fake, "webui", enable=False)["enabled"] is False

    def test_port_forward_update_not_stored(self, fake):
        fake.ignore_writes = True
        with pytest.raises(RuntimeError, match="did not store"):
            ops.port_forward_update(fake, "webui", ip="192.168.0.20")


# ── Devices inventory ──────────────────────────────────────────────────

MANUF_SAMPLE = """# comment line
00:00:0C         \tCisco       \tCisco Systems, Inc
11:22:33         \tAcme        \tAcme Networks Ltd.
00:1B:C5:00:00/36\tConverging  \tConverging Systems Inc.
"""


class TestDevices:
    @pytest.fixture
    def db(self):
        from cli_anything.tplink.core import devices as dev
        return dev.parse_vendor_db(MANUF_SAMPLE.splitlines(True))

    def test_norm_and_private(self):
        from cli_anything.tplink.core import devices as dev
        assert dev.norm_mac("aa:bb:cc:dd:ee:ff") == "AA-BB-CC-DD-EE-FF"
        assert dev.is_private_mac("02-42-AC-11-00-02")
        assert dev.is_private_mac("A6-87-88-35-67-4A")
        assert not dev.is_private_mac("F0-EF-86-05-8B-0D")
        with pytest.raises(ValueError):
            dev.norm_mac("nope")

    def test_vendor_lookup(self, db):
        from cli_anything.tplink.core import devices as dev
        assert dev.vendor_for("00-00-0C-12-34-56", db) == "Cisco Systems, Inc"
        assert dev.vendor_for("00-1B-C5-00-00-07", db) == "Converging Systems Inc."  # /36 block
        assert dev.vendor_for("00-1B-C5-99-00-07", db) is None
        assert dev.vendor_for("A6-87-88-35-67-4A", db) == dev.PRIVATE
        assert dev.vendor_for("00-00-0C-12-34-56", None) is None

    def test_merge(self, fake, db):
        from cli_anything.tplink.core import devices as dev
        devices = backend.to_dict(fake.get_status().devices)
        leases = [{"macaddr": "11-22-33-44-55-66", "ipaddr": "192.168.0.10", "hostname": "laptop",
                   "lease_time": "1:00:00"},
                  {"macaddr": "AA-AA-AA-00-00-01", "ipaddr": "192.168.0.99", "hostname": "old",
                   "lease_time": "0:10:00"}]
        res = [{"macaddr": "11-22-33-44-55-77", "ipaddr": "192.168.0.11", "hostname": "UNKNOWN",
                "enabled": True},
               {"macaddr": "11-22-33-44-55-88", "ipaddr": "192.168.15.5", "hostname": "", "enabled": False}]
        rows = dev.merge(devices, leases, res, db)
        assert [r["hostname"] for r in rows] == ["laptop", "nas", "phone"]
        by = {r["hostname"]: r for r in rows}
        assert by["laptop"]["address_source"] == "dhcp"
        assert by["laptop"]["vendor"] == "Acme Networks Ltd."
        assert by["nas"]["address_source"] == "reserved"
        assert "reservation is for 192.168.15.5" in by["phone"]["notes"]
        assert "reservation disabled" in by["phone"]["notes"]
        assert all(r["online"] for r in rows)

        full = dev.merge(devices, leases, res, db, include_offline=True)
        offline = [r for r in full if not r["online"]]
        assert [r["hostname"] for r in offline] == ["old"]

    def test_merge_sort(self, fake):
        from cli_anything.tplink.core import devices as dev
        devices = backend.to_dict(fake.get_status().devices)
        devices[2]["traffic_usage"] = 999
        assert dev.merge(devices, [], [], sort="traffic")[0]["hostname"] == "phone"
        assert [r["hostname"] for r in dev.merge(devices, [], [], sort="name")] == ["laptop", "nas", "phone"]
        with pytest.raises(ValueError):
            dev.merge(devices, [], [], sort="bogus")

    def test_inventory_warns_without_vendor_db(self, fake):
        from cli_anything.tplink.core import devices as dev
        inv = dev.inventory(fake)
        assert inv["online"] == 3 and inv["offline"] == 0
        assert any("update-vendors" in w for w in inv["warnings"])

    def test_humanize(self):
        from cli_anything.tplink.core import devices as dev
        assert dev.human_duration(241339) == "2d 19h"
        assert dev.human_duration(125) == "2m"
        assert dev.human_bytes(13900691) == "13.3 MB"
        assert dev.human_bytes(None) is None

    def test_update_vendors_from_file(self, tmp_path):
        from cli_anything.tplink.core import devices as dev
        src = tmp_path / "manuf"
        src.write_text(MANUF_SAMPLE + "".join(f"AA:{i // 256:02X}:{i % 256:02X}\tX\tVendor {i}\n"
                                              for i in range(1200)))
        out = dev.download_vendor_db(dest=tmp_path / "db", source=str(src))
        assert out["entries"] > 1000 and (tmp_path / "db").exists()

    def test_update_vendors_rejects_junk(self, tmp_path):
        from cli_anything.tplink.core import devices as dev
        src = tmp_path / "junk"
        src.write_text("<html>Request Rejected</html>")
        with pytest.raises(RuntimeError, match="looks wrong"):
            dev.download_vendor_db(dest=tmp_path / "db", source=str(src))
        assert not (tmp_path / "db").exists()

    def test_devices_cli(self, cli_with, monkeypatch, tmp_path):
        from cli_anything.tplink.core import devices as dev
        db_file = tmp_path / "manuf"
        db_file.write_text(MANUF_SAMPLE)
        monkeypatch.setattr(dev, "VENDOR_DB", db_file)
        r = cli_with("--json", "devices", "--sort", "name")
        assert r.exit_code == 0, r.output
        data = json.loads(r.output)
        assert data["online"] == 3
        assert data["devices"][0]["vendor"] == "Acme Networks Ltd."
        assert data["warnings"] == []
        r = cli_with("devices", "--no-vendors")
        assert r.exit_code == 0, r.output
        assert "VENDOR" not in r.output and "laptop" in r.output


# ── CLI ────────────────────────────────────────────────────────────────


class TestCLI:
    def test_info_json(self, cli_with):
        r = cli_with("--json", "info")
        assert r.exit_code == 0, r.output
        assert json.loads(r.output)["model"] == "Archer AX20"

    def test_clients_table(self, cli_with):
        r = cli_with("clients", "list", "--kind", "wired")
        assert r.exit_code == 0
        assert "nas" in r.output and "laptop" not in r.output

    def test_wifi_off_multiple_bands(self, cli_with, fake):
        r = cli_with("--json", "wifi", "off", "--network", "guest", "--band", "2g", "--band", "5g")
        assert r.exit_code == 0, r.output
        assert [c[1] for c in fake.calls] == [Connection.GUEST_2G, Connection.GUEST_5G]

    def test_reboot_requires_yes_noninteractive(self, cli_with, fake):
        r = cli_with("--json", "reboot")
        assert r.exit_code == 1
        assert "--yes" in json.loads(r.output)["error"]
        assert ("reboot",) not in fake.calls

    def test_reboot_with_yes(self, cli_with, fake):
        r = cli_with("--json", "reboot", "--yes")
        assert r.exit_code == 0
        assert ("reboot",) in fake.calls

    def test_reservation_add(self, cli_with, fake):
        r = cli_with("dhcp", "reservations", "add", "11:22:33:44:55:99", "192.168.0.50", "--comment", "tv")
        assert r.exit_code == 0, r.output
        assert fake.calls[-1] == ("add_res", "11:22:33:44:55:99", "192.168.0.50", "tv")

    def test_port_forwards_group_lists_by_default(self, cli_with):
        r = cli_with("--json", "port-forwards")
        assert r.exit_code == 0, r.output
        assert json.loads(r.output)[0]["name"] == "webui"

    def test_port_forwards_update_cli(self, cli_with, fake):
        r = cli_with("--json", "port-forwards", "update", "webui", "--disable")
        assert r.exit_code == 0, r.output
        assert fake.calls[-1] == ("upd_pf", "webui", None, False)

    def test_reservations_update_cli(self, cli_with, fake):
        r = cli_with("--json", "dhcp", "reservations", "update", "11-22-33-44-55-AA", "--ip", "192.168.0.50")
        assert r.exit_code == 0, r.output
        assert fake.calls[-1] == ("upd_res", "11-22-33-44-55-AA", "192.168.0.50", None, None)

    def test_config_set_show_redacts(self, cli_with, cfg_dir):
        assert cli_with("config", "set", "host", "192.168.1.1").exit_code == 0
        assert cli_with("config", "set", "password", "pw").exit_code == 0
        r = cli_with("--json", "config", "show")
        data = json.loads(r.output)
        assert data["host"] == "192.168.1.1"
        assert data["password"] == "********"

    def test_error_json_shape(self, cfg_dir):
        from cli_anything.tplink import tplink_cli
        r = CliRunner().invoke(tplink_cli.cli, ["--json", "status"])
        assert r.exit_code == 1
        assert "password" in json.loads(r.output)["error"].lower()
