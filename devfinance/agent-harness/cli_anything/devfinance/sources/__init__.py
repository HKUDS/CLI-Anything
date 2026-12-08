"""Sources = sibling harnesses read through their --json output.

Each module has NAME, EXE, fetch(run, month) -> list[Line], and optionally
unused(run, today) -> list[dict]. `run` is (exe, args) -> dict.
github.fetch also takes the config "github" account.
"""

from cli_anything.devfinance.sources import aws, github, hetzner, openai, porkbun, stripe, vercel

SOURCES = {m.NAME: m for m in (stripe, hetzner, porkbun, aws, openai, github, vercel)}
