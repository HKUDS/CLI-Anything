import json

from click.testing import CliRunner

from cli_anything.medical_literature.cli import cli
from cli_anything.medical_literature.models import Study


def test_search_end_to_end_with_offline_source_fixtures(monkeypatch, tmp_path):
    results = {
        "PubMed": [Study(
            title="A review", source="PubMed",
            evidence_level="Systematic review/meta-analysis",
            pmid="12345", doi="10.1000/review", abstract="Review abstract.",
        )],
        "Europe PMC": [],
        "ClinicalTrials.gov": [Study(
            title="A registered study", source="ClinicalTrials.gov",
            evidence_level="Clinical trial registry", nct_id="NCT01234567",
        )],
        "OpenAlex": [],
    }

    def fake_search_all(query, limit):
        consulted = [
            {"source": name, "status": "ok", "results": str(len(records))}
            for name, records in results.items()
        ]
        return [study for records in results.values() for study in records], consulted, []

    monkeypatch.setattr("cli_anything.medical_literature.cli.search_all", fake_search_all)
    log_path = tmp_path / "log.jsonl"
    result = CliRunner().invoke(cli, [
        "search", "intervention condition", "--confirm-anonymized",
        "--json", "--log-path", str(log_path),
    ])
    assert result.exit_code == 0, result.output
    report = json.loads(result.output)
    assert report["result_count"] == 2
    assert report["studies"][0]["pmid"] == "12345"
    assert report["studies"][1]["nct_id"] == "NCT01234567"
    assert json.loads(log_path.read_text(encoding="utf-8"))["sources_consulted"] == report["sources_consulted"]
