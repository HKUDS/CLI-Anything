"""Unit tests for the REST console backend (no server required)."""

import json
import urllib.request

import pytest

from cli_anything.opensimulator.core.output import emit_result
from cli_anything.opensimulator.utils.opensim_backend import (
    ConsoleError,
    ConsoleResult,
    OpenSimConsole,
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
    base, user, password = resolve_creds("http://other:8080", user="u", password="p")
    assert base == "http://other:8080"
    assert user == "u"
    assert password == "p"


def test_console_result_redacted_command_defaults_to_command():
    result = ConsoleResult("show version", [(1, "Version: ...")])
    assert result.redacted_command == "show version"


def test_emit_result_json_uses_redacted_command(capsys):
    result = ConsoleResult(
        'save iar "Alice" "Chung" "/" "secret-value" a.iar',
        [(1, "ok")],
        redacted_command='save iar "Alice" "Chung" "/" "***" a.iar',
    )
    emit_result(result, True)
    data = json.loads(capsys.readouterr().out)
    assert data["command"] == 'save iar "Alice" "Chung" "/" "***" a.iar'


# -- run() polling loop ------------------------------------------------
# ReadResponses is a long-polling, incremental endpoint: each poll returns
# only lines produced since the previous poll. run() must accumulate every
# poll's lines and must fail (not return empty) when the prompt never arrives.


def test_run_accumulates_output_across_polls(monkeypatch):
    console = OpenSimConsole(url="http://x", user="u", password="p")
    monkeypatch.setattr(console, "_start_session", lambda: "sid")

    priming = (
        '<ConsoleSession>'
        '<Line Number="1" Prompt="false" Input="false">boot</Line>'
        "</ConsoleSession>"
    )
    feeds = [
        '<ConsoleSession><Line Number="10" Prompt="false" Input="false">first</Line></ConsoleSession>',
        '<ConsoleSession><Line Number="11" Prompt="false" Input="false">second</Line>'
        '<Line Number="12" Prompt="true" Input="false">Region #</Line></ConsoleSession>',
    ]
    state = {"primed": False}

    def fake_read(sid):
        if not state["primed"]:
            state["primed"] = True
            return priming
        return feeds.pop(0) if feeds else "<ConsoleSession></ConsoleSession>"

    monkeypatch.setattr(console, "_read_responses", fake_read)
    monkeypatch.setattr(console, "_req", lambda *a, **k: "")  # SessionCommand no-op

    result = console.run("show version", settle=0)
    assert [t for _, t in result.lines] == ["first", "second"]


def test_run_raises_console_error_on_prompt_timeout(monkeypatch):
    console = OpenSimConsole(url="http://x", user="u", password="p")
    monkeypatch.setattr(console, "_start_session", lambda: "sid")
    monkeypatch.setattr(
        console,
        "_read_responses",
        lambda sid: '<ConsoleSession><Line Number="2" Prompt="false" Input="false">'
        "partial</Line></ConsoleSession>",
    )
    monkeypatch.setattr(console, "_req", lambda *a, **k: "")

    with pytest.raises(ConsoleError):
        console.run("save oar region.oar", settle=0, timeout=0.05)


def test_run_timeout_error_uses_redacted_command(monkeypatch):
    console = OpenSimConsole(url="http://x", user="u", password="p")
    monkeypatch.setattr(console, "_start_session", lambda: "sid")
    monkeypatch.setattr(
        console,
        "_read_responses",
        lambda sid: '<ConsoleSession><Line Number="2" Prompt="false" Input="false">'
        "partial</Line></ConsoleSession>",
    )
    monkeypatch.setattr(console, "_req", lambda *a, **k: "")

    cmd = 'save iar "Alice" "Chung" "/" "secret-value" a.iar'
    redacted = 'save iar "Alice" "Chung" "/" "***" a.iar'
    with pytest.raises(ConsoleError) as exc:
        console.run(cmd, redacted_command=redacted, settle=0, timeout=0.05)
    message = str(exc.value)
    assert "secret-value" not in message
    assert "***" in message


def test_req_wraps_transport_timeout_in_console_error(monkeypatch):
    console = OpenSimConsole(url="http://x", user="u", password="p")

    def stall(*args, **kwargs):
        raise TimeoutError("the read timed out")

    monkeypatch.setattr(urllib.request, "urlopen", stall)
    with pytest.raises(ConsoleError):
        console._req("/ReadResponses/sid/")
