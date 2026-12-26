"""Unit tests for the REST console backend (no server required)."""

from cli_anything.opensimulator.utils.opensim_backend import (
    ConsoleResult,
    parse_lines,
    resolve_creds,
)


def test_parse_lines_decodes_entities_and_flags():
    xml = (
        '<ConsoleSession>'
        '<Line Number="1" Level="normal" Input="false">startup log</Line>'
        '<Line Number="227" Level="" Prompt="false" Command="false" Input="false">'
        "Version: OpenSim 0.9.3.0 &lt;x&gt; &amp; y</Line>"
        '<Line Number="226" Level="" Prompt="false" Command="false" Input="true">show version</Line>'
        '<Line Number="228" Level="" Prompt="true" Command="true" Input="false">Region #</Line>'
        "</ConsoleSession>"
    )
    parsed = parse_lines(xml)
    assert parsed == [
        (1, "startup log", False, False),
        (227, "Version: OpenSim 0.9.3.0 <x> & y", False, False),
        (226, "show version", False, True),
        (228, "Region #", True, False),
    ]


def test_console_result_text_joins_lines():
    result = ConsoleResult("show regions", [(10, "Region Foo"), (11, "Region Bar")])
    assert result.text == "Region Foo\nRegion Bar"
    assert result.command == "show regions"


def test_resolve_creds_defaults_when_env_unset(monkeypatch):
    monkeypatch.delenv("OPENSIM_CONSOLE_URL", raising=False)
    monkeypatch.delenv("OPENSIM_CONSOLE_USER", raising=False)
    monkeypatch.delenv("OPENSIM_CONSOLE_PASS", raising=False)
    base, user, password = resolve_creds()
    assert base == "http://127.0.0.1:9000"
    assert user == ""
    assert password == ""


def test_resolve_creds_cli_args_override_env(monkeypatch):
    monkeypatch.setenv("OPENSIM_CONSOLE_URL", "http://localhost:9999")
    base, user, password = resolve_creds(url="http://other:8080", user="u", password="p")
    assert base == "http://other:8080"
    assert user == "u"
    assert password == "p"
