from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass
class Study:
    title: str
    source: str
    evidence_level: str
    authors: str = ""
    journal: str = ""
    year: str = ""
    pmid: str = ""
    doi: str = ""
    nct_id: str = ""
    abstract: str = ""
    url: str = ""
    status: str = ""
    retracted: bool | None = None
    citation_count: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def dedupe_key(self) -> str:
        if self.pmid:
            return f"pmid:{self.pmid.casefold()}"
        if self.doi:
            return f"doi:{self.doi.casefold().removeprefix('https://doi.org/')}"
        if self.nct_id:
            return f"nct:{self.nct_id.casefold()}"
        return f"title:{' '.join(self.title.casefold().split())}"


EVIDENCE_ORDER = {
    "Guideline": 0,
    "Systematic review/meta-analysis": 1,
    "Randomized controlled trial": 2,
    "Observational study": 3,
    "Other study": 4,
    "Clinical trial registry": 5,
}


def classify_evidence(title: str, publication_types: list[str] | str = "") -> str:
    values = publication_types if isinstance(publication_types, list) else [publication_types]
    text = f"{title} {' '.join(values)}".casefold()
    if "guideline" in text or "practice guideline" in text or "consensus" in text:
        return "Guideline"
    if any(term in text for term in ("meta-analysis", "systematic review", "systematic reviews")):
        return "Systematic review/meta-analysis"
    if any(term in text for term in (
        "randomized controlled trial", "randomised controlled trial",
        "randomized clinical trial", "randomised clinical trial",
    )):
        return "Randomized controlled trial"
    if any(term in text for term in ("cohort", "case-control", "cross-sectional", "observational")):
        return "Observational study"
    return "Other study"


def sort_studies(studies: list[Study]) -> list[Study]:
    return sorted(
        studies,
        key=lambda study: (
            EVIDENCE_ORDER.get(study.evidence_level, len(EVIDENCE_ORDER)),
            -(int(study.year) if study.year.isdigit() else 0),
            study.title.casefold(),
        ),
    )


def merge_studies(studies: list[Study]) -> list[Study]:
    merged: dict[str, Study] = {}
    for study in studies:
        existing = merged.get(study.dedupe_key)
        if existing is None:
            merged[study.dedupe_key] = study
            continue
        for field in ("authors", "journal", "year", "pmid", "doi", "nct_id", "abstract", "url", "status"):
            if not getattr(existing, field) and getattr(study, field):
                setattr(existing, field, getattr(study, field))
        if study.retracted is not None:
            existing.retracted = study.retracted
        if study.citation_count is not None:
            existing.citation_count = max(existing.citation_count or 0, study.citation_count)
        if EVIDENCE_ORDER.get(study.evidence_level, 99) < EVIDENCE_ORDER.get(existing.evidence_level, 99):
            existing.evidence_level = study.evidence_level
    return sort_studies(list(merged.values()))
