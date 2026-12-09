from cli_anything.medical_literature.models import Study, merge_studies


def test_core_deduplicates_records_and_prioritizes_reviews():
    studies = merge_studies([
        Study(title="Trial", source="PubMed", evidence_level="Randomized controlled trial", pmid="1"),
        Study(title="Same trial", source="OpenAlex", evidence_level="Other study", pmid="1", doi="10.1/trial"),
        Study(title="Review", source="Europe PMC", evidence_level="Systematic review/meta-analysis", pmid="2"),
    ])
    assert [study.pmid for study in studies] == ["2", "1"]
    assert studies[1].doi == "10.1/trial"
