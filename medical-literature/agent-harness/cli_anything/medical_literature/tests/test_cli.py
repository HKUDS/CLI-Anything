from click.testing import CliRunner

from cli_anything.medical_literature.cli import cli, validate_query
from cli_anything.medical_literature.models import Study


def test_validate_query_rejects_obvious_personal_identifiers():
    assert validate_query("heart failure in someone@example.com")
    assert validate_query("DOB: 01/02/1980")
    assert validate_query("call 212-555-1212")
    assert validate_query("MRN: A123456")
    assert validate_query("heart failure randomized trial") is None


def test_search_requires_anonymization_confirmation():
    result = CliRunner().invoke(cli, ["search", "heart failure"])
    assert result.exit_code != 0
    assert "--confirm-anonymized" in result.output


def test_search_writes_report_and_query_log(monkeypatch, tmp_path):
    study = Study(
        title="A trial", source="PubMed", evidence_level="Randomized controlled trial",
        pmid="123", abstract="Source abstract.",
    )
    monkeypatch.setattr(
        "cli_anything.medical_literature.cli.search_all",
        lambda query, limit: ([study], [{"source": "PubMed", "status": "ok", "results": "1"}], []),
    )
    log_path = tmp_path / "search-log.jsonl"
    result = CliRunner().invoke(cli, [
        "search", "heart failure", "--confirm-anonymized", "--log-path", str(log_path),
    ])
    assert result.exit_code == 0, result.output
    assert "PMID: 123" in result.output
    assert "Source abstract." in result.output
    logged = log_path.read_text(encoding="utf-8")
    assert '"query": "heart failure"' in logged
    assert "Source abstract." not in logged
