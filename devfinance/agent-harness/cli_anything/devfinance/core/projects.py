"""Which of your projects a line belongs to. Applied at report time, so a
config change re-labels old snapshots too.

Order, first hit wins:
  1. config projects map: an id equal to the line's item or vendor project
     value, listed under the line's source.
  2. the vendor's own project value (AWS tag, Vercel project, OpenAI
     project_id, GitHub repo, Stripe product metadata.project, Hetzner label).
  3. "unassigned".
"""

from __future__ import annotations

from cli_anything.devfinance.core.config import UNASSIGNED


def index(projects: dict) -> dict:
    """(source, id) -> project name. Config load already refused duplicates."""
    return {(src, i): name for name, by_src in projects.items() for src, ids in by_src.items() for i in ids}


def resolve(line, idx: dict) -> str:
    for key in (line.item, line.project):
        if key is not None and (line.source, key) in idx:
            return idx[(line.source, key)]
    return line.project or UNASSIGNED
