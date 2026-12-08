"""What ledger sync should do in Firefly, as a pure plan.

Each spend line has a stable description, "<source> <item> <month>", so it
maps to at most one Firefly withdrawal on that account in that month.
booked comes from Firefly itself (transactions list), not from a local
log, so the plan is right from any machine.

    not booked                 → create
    booked, same amount        → unchanged
    booked, other amount       → update that transaction (estimate moved)
    booked more than once      → conflict: left alone, the user picks one
    booked by devfinance, but no longer in the snapshot → orphan: reported,
                                 never deleted
"""

from __future__ import annotations

from decimal import Decimal

TAG = "cli-anything-devfinance"


def description(line) -> str:
    return f"{line.source} {line.item} {line.month}"


def booked_from_firefly(pages: list[dict], account_id: int) -> dict:
    """description -> [{"id", "amount", "tags"}] from `transactions list` pages.
    Only withdrawals paid from account_id count.

    Strict: a row missing id, description, amount or source_id raises
    (KeyError/TypeError) instead of being skipped. A skipped row would look
    "not booked" and get created a second time.
    """
    out: dict = {}
    for page in pages:
        for group in page["data"]:
            for t in group["attributes"]["transactions"]:
                if str(t["source_id"]) != str(account_id) or t.get("type", "withdrawal") != "withdrawal":
                    continue
                Decimal(str(t["amount"]))  # must be a number
                out.setdefault(str(t["description"]), []).append(
                    {"id": str(group["id"]), "amount": str(t["amount"]), "tags": t.get("tags") or []})
    return out


def plan(planned: list[dict], booked: dict) -> dict:
    """planned: [{"description", "amount", ...}] from the snapshot."""
    result = {"create": [], "update": [], "unchanged": [], "conflicts": [], "orphans": []}
    wanted = {p["description"] for p in planned}
    for p in planned:
        hits = booked.get(p["description"]) or []
        if not hits:
            result["create"].append(p)
        elif len(hits) > 1:
            result["conflicts"].append({"description": p["description"],
                                        "ids": [h["id"] for h in hits], "now": p["amount"]})
        elif Decimal(hits[0]["amount"]) == Decimal(p["amount"]):
            result["unchanged"].append({"description": p["description"], "id": hits[0]["id"]})
        else:
            result["update"].append({**p, "id": hits[0]["id"], "booked": hits[0]["amount"]})
    for desc, hits in sorted(booked.items()):
        if desc not in wanted and any(TAG in h["tags"] for h in hits):
            result["orphans"].append({"description": desc, "ids": [h["id"] for h in hits]})
    return result
