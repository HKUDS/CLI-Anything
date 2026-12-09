# CLI-Anything Medical Literature

A local Python CLI that searches literature records and creates a deterministic, citation-first evidence brief. It prioritizes guidelines and systematic reviews, then randomized trials and observational studies. It does not diagnose or make patient-specific treatment recommendations.

## Install

```bash
cd medical-literature/agent-harness
python -m pip install -e .
```

Requires Python 3.10 or later. No API keys or remote model are used.

Run the focused tests with:

```bash
python -m pip install -e ".[dev]"
python -m pytest cli_anything/medical_literature/tests
```

## Search

```bash
cli-anything-medical-literature search "SGLT2 inhibitors heart failure" --confirm-anonymized
cli-anything-medical-literature search "SGLT2 inhibitors heart failure" --confirm-anonymized --json
```

Searches PubMed (NCBI E-utilities), Europe PMC, ClinicalTrials.gov, and OpenAlex. Results are deduplicated and sorted by inferred evidence type. Each record includes its source identifiers, source link, abstract when available, and OpenAlex citation/retraction metadata when available. ClinicalTrials.gov results are identified as registry records, not as evidence of efficacy.

The JSONL search log is written locally to `%LOCALAPPDATA%/cli-anything-medical-literature/search-log.jsonl` on Windows or `$XDG_STATE_HOME/cli-anything-medical-literature/search-log.jsonl` (defaulting to `~/.local/state/...`) elsewhere. Override it with `--log-path`. It stores the query, UTC timestamp, sources consulted, and result count, but not abstracts.

## Privacy and clinical safety

- Search terms are sent to the named external literature services. Do not include names, dates of birth, record numbers, case narratives, or other patient-identifying information. The confirmation flag is an explicit user check, not a guarantee that a query is anonymous.
- The CLI blocks some obvious identifiers (email addresses, common phone-number patterns, and explicit DOB phrases), but automated detection is incomplete. Use a generalized research question only.
- No LLM is used. Abstract text is source text, not an independently verified synthesis; the CLI does not infer a treatment effect from it.
- Evidence type is heuristically classified from source metadata and title; it is not a quality appraisal or risk-of-bias assessment.
- Sample size and conflicts of interest are not assessed automatically; check the full text.
- OpenAlex retraction metadata may be missing or stale. A missing flag is not evidence that a study is unretracted.
- All findings require physician verification against full text and current guidance. This is study material only, not medical advice.

## Current source coverage

PubMed, Europe PMC, ClinicalTrials.gov, and OpenAlex are queried directly. Cochrane records may appear when indexed in PubMed or Europe PMC, but the Cochrane Library itself is not queried. AIFA, ISS/SNLG, and EMA guidance are not directly searched yet and must be checked separately. Search failures are reported in the brief rather than silently treated as empty results.
