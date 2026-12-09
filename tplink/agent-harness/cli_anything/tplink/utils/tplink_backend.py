"""TP-Link backend — config, credentials, and a logged-in router session.

Wraps the `tplinkrouterc6u` library, which speaks the encrypted LuCI web
protocol used by Archer routers (AX20, AX10, AX50, C6, C80, ...).

TP-Link routers allow a single admin web session at a time, so every
command logs in, does its work, and logs out again (see `router_session`).
"""
from __future__ import annotations

import dataclasses
import json
import os
from contextlib import contextmanager
from datetime import datetime
from enum import Enum
from ipaddress import IPv4Address, IPv6Address
from pathlib import Path
from typing import Any, Iterator, Optional

CONFIG_DIR = Path.home() / ".config" / "cli-anything-tplink"
CONFIG_FILE = CONFIG_DIR / "config.json"

DEFAULTS = {
    "host": "192.168.0.1",
    "username": "admin",
    "client": "auto",
    "timeout": 30,
    "verify_ssl": True,
}

ENV_VARS = {
    "host": "TPLINK_HOST",
    "username": "TPLINK_USERNAME",
    "password": "TPLINK_PASSWORD",
    "client": "TPLINK_CLIENT",
}

CONFIG_KEYS = ("host", "username", "password", "client", "timeout", "verify_ssl")


# ── Config ─────────────────────────────────────────────────────────────


def load_config() -> dict:
    if not CONFIG_FILE.exists():
        return {}
    try:
        with open(CONFIG_FILE, "r") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, IOError):
        return {}


def save_config(config: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    # Create with 0600 before writing so the password is never world-readable.
    fd = os.open(CONFIG_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(config, f, indent=2)
    CONFIG_FILE.chmod(0o600)


def coerce_config_value(key: str, value: str) -> Any:
    if key not in CONFIG_KEYS:
        raise ValueError(f"Unknown config key '{key}'. Valid keys: {', '.join(CONFIG_KEYS)}")
    if key == "timeout":
        try:
            return int(value)
        except ValueError:
            raise ValueError("timeout must be an integer (seconds)")
    if key == "verify_ssl":
        lowered = str(value).lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
        raise ValueError("verify_ssl must be true or false")
    return value


def resolve_settings(overrides: Optional[dict] = None) -> dict:
    """Merge settings: CLI overrides > environment > config file > defaults."""
    overrides = {k: v for k, v in (overrides or {}).items() if v is not None}
    config = load_config()
    settings = dict(DEFAULTS)
    for key in CONFIG_KEYS:
        if key in config and config[key] is not None:
            settings[key] = config[key]
        env_name = ENV_VARS.get(key)
        if env_name and os.environ.get(env_name):
            settings[key] = os.environ[env_name]
        if key in overrides:
            settings[key] = overrides[key]
    return settings


def redact(settings: dict) -> dict:
    out = dict(settings)
    if out.get("password"):
        out["password"] = "********"
    return out


# ── Router session ─────────────────────────────────────────────────────


def _lib():
    try:
        import tplinkrouterc6u  # noqa: F401
    except ImportError:
        raise RuntimeError(
            "tplinkrouterc6u is not installed. Install with: pip install tplinkrouterc6u"
        )
    return tplinkrouterc6u


def available_clients() -> list[str]:
    from tplinkrouterc6u import TplinkRouterProvider
    return sorted(TplinkRouterProvider.get_clients())


def detect(host: str, verify_ssl: bool = True, timeout: int = 30) -> dict:
    """Fingerprint the router WITHOUT sending credentials."""
    lib = _lib()
    try:
        result = lib.TplinkRouterProvider.discover(host, verify_ssl=verify_ssl, timeout=timeout)
    except lib.DetectionError as e:
        raise RuntimeError(f"Could not identify router at {host}: {e}")
    except Exception as e:  # network errors from requests
        raise RuntimeError(f"Could not reach router at {host}: {e}")
    out = {"host": host, **to_dict(result)}
    bits = password_key_bits(host, verify_ssl, timeout)
    if bits:
        out["password_key_bits"] = bits
    return out


def password_key_bits(host: str, verify_ssl: bool = True, timeout: int = 30) -> Optional[int]:
    """Size of the RSA key served by login?form=keys (no credentials sent).

    The library's discovery stops at the 512-bit auth key and never looks at
    this, but it separates classic LuCI (1024-bit, e.g. Archer AX20) from
    V1_11 (>=2048-bit).
    """
    import requests

    base = host if host.startswith(("http://", "https://")) else "http://" + host
    try:
        resp = requests.post(
            base.rstrip("/") + "/cgi-bin/luci/;stok=/login?form=keys",
            params={"operation": "read"}, timeout=min(timeout, 5), verify=verify_ssl,
        )
        modulus = resp.json()["data"]["password"][0]
        int(modulus, 16)
        return len(modulus) * 4
    except Exception:
        return None


def candidate_clients(detection: dict) -> list[str]:
    """Client classes worth one login each, given a passive detection result."""
    if detection.get("client_name"):
        return [detection["client_name"]]
    evidence = detection.get("evidence") or ""
    bits = detection.get("password_key_bits")
    first = []
    if bits == 1024:
        first = ["TplinkRouter"]        # classic LuCI — Archer AX20/AX1800
    elif bits and bits >= 2048:
        first = ["TplinkRouterV1_11"]
    if "SG" in evidence and "AX72" in evidence:
        # 512-bit auth key is also served by SG and AX72 firmwares.
        return first + ["TplinkRouterSG", "TplinkRouterAX72"]
    return first


def probe(settings: dict, candidates: list[str]) -> dict:
    """Try each candidate client with ONE login (and logout). First win returns.

    Costs at most len(candidates) login attempts — keep the list short so a
    wrong password can't trip the router's lockout.
    """
    if not settings.get("password"):
        raise _missing_password_error()
    if not candidates:
        raise RuntimeError(
            "Router type could not be narrowed down. Run `cli-anything-tplink clients-supported` "
            "and set one with `config set client <name>`."
        )
    tried = []
    for name in candidates:
        try:
            router = connect({**settings, "client": name})
        except RuntimeError as e:
            tried.append({"client": name, "error": str(e)})
            continue
        try:
            model = to_dict(router.get_firmware())
        except Exception:
            model = {}
        finally:
            try:
                router.logout()
            except Exception:
                pass
        return {"client_name": name, "login": "ok", **model, "tried": tried}
    raise RuntimeError(
        "No candidate client could log in (check the password; the router may also "
        "lock logins briefly after failures):\n"
        + "\n".join(f"  {t['client']}: {t['error']}" for t in tried)
    )


def _missing_password_error() -> RuntimeError:
    return RuntimeError(
        "Router password not set. Provide it via one of:\n"
        f"  1. export {ENV_VARS['password']}=<password>   (recommended)\n"
        "  2. cli-anything-tplink config set password   (prompts, stored 0600)\n"
        "  3. --password <password>   (visible in shell history)"
    )


def connect(settings: dict):
    """Return an authorized router client. Caller must call logout()."""
    lib = _lib()
    password = settings.get("password")
    if not password:
        raise _missing_password_error()
    host = settings["host"]
    username = settings.get("username") or "admin"
    client_name = settings.get("client") or "auto"
    verify_ssl = bool(settings.get("verify_ssl", True))
    timeout = int(settings.get("timeout", 30))

    try:
        if client_name == "auto":
            # Passive fingerprint first, then at most ONE login attempt, so a
            # wrong guess never burns through the router's login-failure limit.
            return lib.TplinkRouterProvider.get_client_safe(
                host, password, username, verify_ssl=verify_ssl, timeout=timeout
            )
        clients = lib.TplinkRouterProvider.get_clients()
        cls = clients.get(client_name)
        if cls is None:
            raise RuntimeError(
                f"Unknown client '{client_name}'. Run `cli-anything-tplink clients-supported` to list them."
            )
        router = cls(host, password, username, None, verify_ssl, timeout)
        if hasattr(router, "_retry_login_on_403"):
            # Classic LuCI retries a failed login once; keep it to one attempt.
            router._retry_login_on_403 = False
        router.authorize()
        return router
    except RuntimeError:
        raise
    except lib.DetectionError as e:
        raise RuntimeError(
            f"{e}\nRun `cli-anything-tplink detect --login --save` to find the right client "
            "(one login per candidate, at most 3), or set one with `config set client <name>`."
        )
    except lib.AuthorizeError as e:
        raise RuntimeError(f"Login failed for {username}@{host}: {e}")
    except lib.ClientException as e:
        raise RuntimeError(f"Router error: {e}")
    except Exception as e:
        raise RuntimeError(f"Could not connect to {host}: {type(e).__name__}: {e}")


@contextmanager
def router_session(settings: dict) -> Iterator[Any]:
    """Log in, yield the client, always log out (frees the single admin slot)."""
    router = connect(settings)
    try:
        yield router
    except (RuntimeError, ValueError):
        raise
    except NotImplementedError as e:
        raise RuntimeError(f"Not supported by this router: {e}")
    except Exception as e:
        raise RuntimeError(f"Router request failed: {type(e).__name__}: {e}")
    finally:
        try:
            router.logout()
        except Exception:
            pass


# ── Serialization ──────────────────────────────────────────────────────


def to_dict(obj: Any) -> Any:
    """Turn library dataclasses/enums/addresses into JSON-friendly values.

    Fields stored as `_macaddr` etc. are exposed under their public property
    name (`macaddr`), which is how the library presents them.
    """
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, (IPv4Address, IPv6Address)):
        return str(obj)
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        out = {}
        for f in dataclasses.fields(obj):
            name = f.name
            if name.startswith("_"):
                public = name.lstrip("_")
                try:
                    value = getattr(obj, public)
                except Exception:
                    value = getattr(obj, name)
                if value == "None":
                    value = None
                out[public] = to_dict(value)
            else:
                out[name] = to_dict(getattr(obj, name))
        return out
    if isinstance(obj, dict):
        return {str(k): to_dict(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_dict(v) for v in obj]
    # EUI48 and anything else with a sensible str()
    return str(obj)
