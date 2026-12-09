# Medical Literature CLI Operator Guide

## Purpose and boundaries

`cli-anything-medical-literature` is a local command-line research aid for clinicians. It searches bibliographic and trial registries, deduplicates records, groups them by a heuristic evidence type, and displays source abstracts with identifiers. It does not diagnose, recommend treatment for an individual, generate an LLM synthesis, or replace clinician appraisal.

## Install and run

From this directory:

```bash
python -m pip install -e .
cli-anything-medical-literature search "intervention and condition" --confirm-anonymized
```

Add `--json` for a structured report, `--limit` to set the maximum results per source (1-100), and `--log-path` to override the local JSONL search log.

## Data flow

1. The CLI rejects empty queries and a small set of obvious personal identifiers, then requires explicit `--confirm-anonymized`.
2. The same generalized query is sent over HTTPS to PubMed E-utilities, Europe PMC, ClinicalTrials.gov API v2, and OpenAlex.
3. Source records are normalized and deduplicated by PMID, DOI, NCT identifier, then title. The evidence label is inferred from publication type and title.
4. Results are ordered guideline, systematic review/meta-analysis, randomized controlled trial, observational study, other study, and trial registry.
5. A local JSONL entry stores the query, UTC timestamp, sources consulted, and unique result count. Abstracts and full records are not logged.

## Privacy

Never include patient names, dates of birth, record numbers, case narratives, or other identifying details. Search terms are transmitted to third-party literature services and the search query is retained in the local log. Identifier detection is incomplete; the confirmation flag is not an anonymization guarantee. No external language model is called.

## Evidence and source limitations

- PubMed, Europe PMC, ClinicalTrials.gov, and OpenAlex are queried directly.
- Cochrane records can appear if indexed by PubMed or Europe PMC; the Cochrane Library is not queried directly.
- AIFA, ISS/SNLG, and EMA guidance are not directly searched and must be checked separately.
- Evidence categories are heuristic, not a validated evidence grading or risk-of-bias assessment.
- Sample size and conflicts of interest are not extracted. Review full text and current guidance.
- OpenAlex retraction metadata is best-effort. An absent flag does not establish that a study is unretracted.
- Abstracts are reproduced as source text. Every article record shows its available PMID and/or DOI; trial registry records use their NCT identifier.
- Source errors remain visible in the report. An empty result set after a source error is not evidence that no literature exists.

## Validation

```bash
python -m pytest cli_anything/medical_literature/tests
```
