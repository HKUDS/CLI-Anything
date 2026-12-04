"""Sources = sibling harnesses read through their --json output.

Each module has NAME, EXE, fetch(run, month) -> list[Line], and optionally
unused(run, today) -> list[dict]. `run` is (exe, args) -> dict.
"""

from cli_anything.devfinance.sources import hetzner, porkbun, stripe

SOURCES = {m.NAME: m for m in (stripe, hetzner, porkbun)}
