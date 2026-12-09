import pytest

from cli_anything.medical_literature.sources import SourceError, parse_pubmed_xml, _clinical_trial, _openalex_record


def test_parse_pubmed_xml_extracts_citable_source_text():
    xml = b"""<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>12345</PMID><Article>
      <ArticleTitle>Trial title</ArticleTitle><Journal><Title>Journal</Title><JournalIssue><PubDate><Year>2024</Year></PubDate></JournalIssue></Journal>
      <AuthorList><Author><ForeName>Ada</ForeName><LastName>Lovelace</LastName></Author></AuthorList>
      <PublicationTypeList><PublicationType>Randomized Controlled Trial</PublicationType></PublicationTypeList>
      <Abstract><AbstractText Label="RESULTS">A finding.</AbstractText></Abstract><ELocationID EIdType="doi">10.1/demo</ELocationID>
      </Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"""
    result = parse_pubmed_xml(xml)[0]
    assert result.pmid == "12345"
    assert result.doi == "10.1/demo"
    assert result.year == "2024"
    assert result.authors == "Ada Lovelace"
    assert result.abstract == "A finding."
    assert result.evidence_level == "Randomized controlled trial"


def test_pubmed_parser_rejects_entity_expansion():
    xml = b'<!DOCTYPE x [<!ENTITY x "expanded">]><PubmedArticleSet>&x;</PubmedArticleSet>'
    with pytest.raises(SourceError, match="invalid PubMed XML"):
        parse_pubmed_xml(xml)


def test_clinical_trial_is_explicitly_a_registry_record():
    result = _clinical_trial({
        "protocolSection": {
            "identificationModule": {"nctId": "NCT01234567", "briefTitle": "Study"},
            "statusModule": {"overallStatus": "RECRUITING", "studyFirstSubmitDate": "2024-01-03"},
            "descriptionModule": {"briefSummary": "Study summary."},
        },
    })
    assert result is not None
    assert result.evidence_level == "Clinical trial registry"
    assert result.status == "RECRUITING"
    assert result.nct_id == "NCT01234567"


def test_openalex_retraction_flag_is_carried_through():
    result = _openalex_record({
        "title": "A study",
        "ids": {"doi": "https://doi.org/10.1000/example", "pmid": "https://pubmed.ncbi.nlm.nih.gov/42"},
        "publication_year": 2022,
        "is_retracted": True,
        "cited_by_count": 8,
    })
    assert result is not None
    assert result.pmid == "42"
    assert result.retracted is True
    assert result.citation_count == 8
