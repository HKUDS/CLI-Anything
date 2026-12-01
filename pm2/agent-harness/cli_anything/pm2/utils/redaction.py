"""Redaction helpers for PM2 harness output.

PM2's `jlist` and `describe` commands embed the full process environment
(``pm2_env.env``) in their JSON output. That environment commonly holds
API keys, tokens and passwords inherited from the shell that started the
process. Emitting it verbatim -- especially in ``--json`` mode, which agents
consume and forward -- leaks credentials into logs, transcripts and chat.

This module masks sensitive values before they reach any output path.
"""

from typing import Any

import re

MASKED_VALUE = "********"

#: Exact (lower-cased) environment variable names that are always masked.
SENSITIVE_KEYS = {
    "password",
    "passwd",
    "secret",
    "token",
    "access_token",
    "refresh_token",
    "auth_token",
    "authtoken",
    "private_key",
    "privatekey",
    "ssh_key",
    "api_key",
    "apikey",
    "api_secret",
    "apisecret",
    "secret_key",
    "secretkey",
    "authorization",
    "auth",
    "credential",
    "credentials",
    "session_key",
    "sessionkey",
    "license_key",
    "licensekey",
    "bearer",
    "cookie",
    "passphrase",
}

#: Substrings that mark a key as sensitive when they appear in it.
_SENSITIVE_SUBSTRINGS = (
    "_key",
    "_token",
    "_secret",
    "_password",
    "_passwd",
    "_pw",
    "_credential",
    "apikey",
    "api_key",
    "secretkey",
    "secret_key",
    "accesstoken",
    "access_token",
    "authtoken",
    "auth_token",
    "refreshtoken",
    "refresh_token",
    "privatekey",
    "private_key",
    "licensekey",
    "license_key",
    "sessionkey",
    "session_key",
)

#: Whole tokens that mark a key as sensitive when they appear as a
#: separator-delimited part of the name (e.g. ``S_PW``, ``DB_PASSWORD``).
_SENSITIVE_PARTS = {
    "pw",
    "passwd",
    "pass",
    "key",
    "keys",
    "token",
    "tokens",
    "secret",
    "secrets",
    "password",
    "passwords",
    "credential",
    "credentials",
    "auth",
    "bearer",
    "cookie",
    "passphrase",
}

#: Keys that look sensitive by name but carry no secret material.
_ALLOWED_KEYS = {
    "hermes_redact_secrets",
    "pwd",
    "key_count",
    "public_key",
    "pubkey",
    "keyid",
    "key_id",
    "token_count",
    "token_type",
    "auth_type",
}


def is_sensitive_key(key: str) -> bool:
    """Return True when an environment variable name looks like a secret.

    Args:
        key: Environment variable name.

    Returns:
        True if the value should be masked.
    """
    lowered = str(key).lower()
    if lowered in _ALLOWED_KEYS:
        return False
    if lowered in SENSITIVE_KEYS:
        return True
    if any(marker in lowered for marker in _SENSITIVE_SUBSTRINGS):
        return True
    # Separator-delimited parts catch abbreviated forms such as ``S_PW``
    # or ``DB_PASS`` that the substring list cannot match.
    parts = {p for p in re.split(r"[^a-z0-9]+", lowered) if p}
    return bool(parts & _SENSITIVE_PARTS)


def mask_value(value: Any) -> Any:
    """Mask a single value, preserving non-string types."""
    if value is None:
        return value
    if isinstance(value, str):
        if not value:
            return value
        return MASKED_VALUE
    return MASKED_VALUE


def redact_mapping(mapping: Any) -> Any:
    """Return a copy of ``mapping`` with sensitive values masked.

    Nested dictionaries and lists are walked recursively. The input is
    never mutated.
    """
    if isinstance(mapping, dict):
        redacted = {}
        for key, item in mapping.items():
            if is_sensitive_key(key):
                redacted[key] = mask_value(item)
            else:
                redacted[key] = redact_mapping(item)
        return redacted
    if isinstance(mapping, list):
        return [redact_mapping(item) for item in mapping]
    if isinstance(mapping, tuple):
        return tuple(redact_mapping(item) for item in mapping)
    return mapping


def redact_process_env(process: Any) -> Any:
    """Redact the environment of a PM2 process record.

    PM2 stores the environment of the managed process in two places:
    a nested ``pm2_env.env`` mapping, and flattened directly onto the
    ``pm2_env`` object itself. Both are walked so that no secret survives.

    Everything whose key looks like a secret is masked; the rest is
    preserved so operators can still inspect things like ``NODE_ENV`` or
    ``PATH``.
    """
    if not isinstance(process, dict):
        return process
    pm2_env = process.get("pm2_env")
    if not isinstance(pm2_env, dict):
        return process
    redacted = dict(process)
    redacted["pm2_env"] = redact_mapping(pm2_env)
    return redacted


def redact_processes(processes: Any) -> Any:
    """Redact every process record in a PM2 ``jlist`` payload."""
    if isinstance(processes, list):
        return [redact_process_env(p) for p in processes]
    return redact_process_env(processes)
