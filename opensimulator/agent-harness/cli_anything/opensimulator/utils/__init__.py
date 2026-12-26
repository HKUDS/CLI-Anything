"""Shared utilities: the REST console backend client."""

from cli_anything.opensimulator.utils.opensim_backend import (
    DEFAULT_URL,
    ConsoleError,
    ConsoleResult,
    OpenSimConsole,
    resolve_creds,
)

__all__ = [
    "DEFAULT_URL",
    "ConsoleError",
    "ConsoleResult",
    "OpenSimConsole",
    "resolve_creds",
]
