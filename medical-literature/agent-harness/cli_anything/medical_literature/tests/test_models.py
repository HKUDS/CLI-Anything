from cli_anything.medical_literature.models import Study, classify_evidence, merge_studies


def test_classify_evidence_prioritizes_guideline_and_reviews():
    assert classify_evidence("A meta-analysis and clinical guideline", []) == "Guideline"
    assert classify_evidence("Effects of intervention", ["Systematic Review"]) == "Systematic review/meta-analysis"
    assert classify_evidence("Trial", ["Randomized Controlled Trial"]) == "Randomized controlled trial"
    assert classify_evidence("Cohort of adults", []) == "Observational study"


def test_merge_enriches_duplicate_and_sorts_by_evidence():
    studies = [
        Study(title="Trial", source="PubMed", evidence_level="Randomized controlled trial", pmid="12"),
        Study(title="Trial", source="OpenAlex", evidence_level="Other study", pmid="12", doi="10.1/test", retracted=True, citation_count=9),
        Study(title="Review", source="Europe PMC", evidence_level="Systematic review/meta-analysis", pmid="13"),
    ]
    merged = merge_studies(studies)
    assert [study.pmid for study in merged] == ["13", "12"]
    assert merged[1].doi == "10.1/test"
    assert merged[1].retracted is True
    assert merged[1].citation_count == 9


def test_dedupe_key_normalizes_doi_url():
    study = Study(title="X", source="test", evidence_level="Other study", doi="https://doi.org/10.1/AbC")
    assert study.dedupe_key == "doi:10.1/abc"
