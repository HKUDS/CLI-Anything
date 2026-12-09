from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import click

from cli_anything.medical_literature.models import merge_studies
from cli_anything.medical_literature.report import append_search_log, build_report, default_log_path, format_report
from cli_anything.medical_literature.sources import search_all

_OBVIOUS_IDENTIFIER_PATTERNS = (
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE),
    re.compile(r"\b(?:dob|date of birth|born on)\s*[:=]?\s*\d", re.IGNORECASE),
    re.compile(r"\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b"),
    re.compile(r"\b(?:mrn|medical record(?: number)?|patient id|subject id)\s*[:#]?\s*[\w-]+", re.IGNORECASE),
)


def validate_query(query: str) -> str | None:
    if not query.strip():
        return "Search query must not be empty."
    if any(pattern.search(query) for pattern in _OBVIOUS_IDENTIFIER_PATTERNS):
        return "The query appears to contain a personal identifier. Remove it and use a generalized, anonymized clinical question."
    return None


def _emit(report: dict[str, Any], json_output: bool) -> None:
    if json_output:
        click.echo(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        click.echo(format_report(report))


@click.group()
def cli() -> None:
    """Search medical literature and create citation-first evidence briefs."""


@cli.command()
@click.argument("query")
@click.option("--limit", type=click.IntRange(1, 100), default=20, show_default=True, help="Maximum records per source.")
@click.option("--json", "json_output", is_flag=True, help="Write the complete report as JSON.")
@click.option("--log-path", type=click.Path(path_type=Path, dir_okay=False), help="Local JSONL search log path.")
@click.option("--confirm-anonymized", is_flag=True, help="Confirm this is a generalized question with no patient-identifying details.")
def search(query: str, limit: int, json_output: bool, log_path: Path | None, confirm_anonymized: bool) -> None:
    """Search PubMed, Europe PMC, ClinicalTrials.gov, and OpenAlex."""
    error = validate_query(query)
    if error:
        raise click.ClickException(error)
    if not confirm_anonymized:
        raise click.ClickException(
            "Search terms are sent to external literature services. Use only a generalized, anonymized question "
            "and pass --confirm-anonymized after checking it."
        )

    found, consulted, errors = search_all(query.strip(), limit)
    studies = merge_studies(found)
    report = build_report(query.strip(), studies, consulted, errors)
    destination = log_path or default_log_path()
    try:
        append_search_log(destination, query.strip(), consulted, len(studies))
    except OSError as exc:
        raise click.ClickException(f"Could not write local search log at {destination}: {exc}") from exc
    _emit(report, json_output)
    if errors:
        click.echo(f"\nWarning: {len(errors)} source(s) failed; see report for details.", err=True)


def entrypoint() -> int:
    cli()
    return 0


if __name__ == "__main__":
    entrypoint()
