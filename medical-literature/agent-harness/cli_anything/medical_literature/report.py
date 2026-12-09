from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cli_anything.medical_literature.models import Study


def default_log_path() -> Path:
    import os

    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        root = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
    return root / "cli-anything-medical-literature" / "search-log.jsonl"


def append_search_log(path: Path, query: str, consulted: list[dict[str, str]], result_count: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "searched_at": datetime.now(timezone.utc).isoformat(),
        "query": query,
        "sources_consulted": consulted,
        "result_count": result_count,
    }
    with path.open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry, ensure_ascii=False) + "\n")


def build_report(query: str, studies: list[Study], consulted: list[dict[str, str]], errors: list[str]) -> dict[str, Any]:
    return {
        "query": query,
        "searched_at": datetime.now(timezone.utc).isoformat(),
        "sources_consulted": consulted,
        "errors": errors,
        "result_count": len(studies),
        "limitations": [
            "This is a deterministic evidence brief, not an AI-generated synthesis or critical appraisal.",
            "Abstracts and metadata are reproduced from source records; verify full text, study methods, and current guidance.",
            "Sample size, risk of bias, and conflicts of interest are not appraised; inspect full text.",
            "A missing retraction flag means retraction status was not confirmed, not that the study is unretracted.",
            "Clinical and regulatory guidance from AIFA, ISS/SNLG, EMA, and Cochrane is not directly searched in this release.",
        ],
        "studies": [study.to_dict() for study in studies],
        "human_verification_required": True,
        "individual_patient_recommendations": False,
    }


def format_report(report: dict[str, Any]) -> str:
    lines = [
        "# Medical literature evidence brief",
        "",
        f"**Search:** {report['query']}",
        f"**Searched at:** {report['searched_at']}",
        f"**Results:** {report['result_count']}",
        "",
        "## Sources consulted",
    ]
    for source in report["sources_consulted"]:
        suffix = f" ({source['results']} records)" if source["status"] == "ok" else " (failed)"
        lines.append(f"- {source['source']}{suffix}")
    if report["errors"]:
        lines.extend(["", "## Source errors"])
        lines.extend(f"- {error}" for error in report["errors"])

    studies = report["studies"]
    if not studies:
        lines.extend(["", "No records were returned by the sources that responded."])
    else:
        lines.extend(["", "## Evidence records"])
        for study in studies:
            citations = []
            if study["pmid"]:
                citations.append(f"PMID: {study['pmid']}")
            if study["doi"]:
                citations.append(f"DOI: {study['doi']}")
            if study["nct_id"]:
                citations.append(f"NCT: {study['nct_id']} (registry identifier)")
            if not citations:
                citations.append("No PMID, DOI, or NCT identifier available")
            lines.extend([
                "",
                f"### {study['title']}",
                f"**Evidence level:** {study['evidence_level']}",
                f"**Citation:** {'; '.join(citations)}",
                f"**Source:** {study['source']}",
            ])
            if study["year"] or study["journal"]:
                lines.append(f"**Publication:** {'; '.join(part for part in (study['year'], study['journal']) if part)}")
            if study["authors"]:
                lines.append(f"**Authors:** {study['authors']}")
            if study["status"]:
                lines.append(f"**Trial status:** {study['status']}")
            if study["citation_count"] is not None:
                lines.append(f"**OpenAlex citations:** {study['citation_count']} (metadata count, not evidence quality)")
            if study["retracted"] is True:
                lines.append("**Retraction warning:** OpenAlex marks this record as retracted; verify with the publisher.")
            elif study["retracted"] is False:
                lines.append("**Retraction status:** OpenAlex did not mark this record as retracted; this is not a guarantee.")
            else:
                lines.append("**Retraction status:** not confirmed.")
            if study["abstract"]:
                lines.extend(["", "**Source abstract (verbatim):**", "", study["abstract"]])
            if study["url"]:
                lines.extend(["", f"[Open source record]({study['url']})"])
    lines.extend(["", "## Limitations"])
    lines.extend(f"- {limitation}" for limitation in report["limitations"])
    lines.extend([
        "",
        "**For clinician review only.** This brief does not diagnose or recommend treatment for an individual patient.",
    ])
    return "\n".join(lines)
