---
name: "cli-anything-medical-literature"
description: >-
  Citation-first local CLI for searching medical literature and preparing evidence briefs.
---

# cli-anything-medical-literature

Use the local CLI to search PubMed, Europe PMC, ClinicalTrials.gov, and OpenAlex and prepare deterministic evidence briefs. This tool does not diagnose or recommend treatment for individual patients.

## Privacy

Search terms are sent to external literature services. Use only generalized, anonymized research questions; never pass patient names, dates of birth, record numbers, or case narratives. The CLI has incomplete checks for obvious identifiers and cannot guarantee anonymization. Do not submit patient-identifiable information.

## Search

```bash
cli-anything-medical-literature search "intervention and condition" --confirm-anonymized
cli-anything-medical-literature search "intervention and condition" --confirm-anonymized --json
```

`--confirm-anonymized` is required. Each source record includes an evidence category, an available PMID/DOI/NCT identifier, source link, and source abstract where available. Abstracts are reproduced verbatim; this is not a generated cross-study synthesis or critical appraisal. Evidence categories are heuristic. Review full text and verify current guidance before relying on findings.

The search log is kept locally and stores the query, timestamp, source status, and result count. See the CLI README for its default path and current source coverage.
