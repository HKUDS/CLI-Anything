"""Backend client for the OpenSimulator REST console.

OpenSimulator exposes a command console over HTTP when the simulator is started
with ``-console=rest`` (and ``ConsoleUser`` / ``ConsolePass`` are set under the
``[Network]`` section of ``OpenSim.ini``). This client speaks that protocol:

    1. POST /StartSession/             -> SessionID
    2. GET  /ReadResponses/<ID>/       -> buffered console output
    3. POST /SessionCommand/<ID>/      -> send a console command
    4. poll ReadResponses until the completion prompt arrives

Every CLI command ultimately calls :meth:`OpenSimConsole.run` with a console
command string and receives the server's response text in return.

Credentials are read ONLY from the environment (``OPENSIM_CONSOLE_USER`` and
``OPENSIM_CONSOLE_PASS``, with ``OPENSIM_CONSOLE_URL`` for the endpoint). There
is deliberately no fallback credential in source: if the env vars are unset the
client raises :class:`ConsoleError` with a clear message.
"""

import base64
import html
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_URL = "http://127.0.0.1:9000"

# A <Line> element looks like one of:
#   <Line Number="1" Level="normal" Input="false">startup log text</Line>
#   <Line Number="227" Level="" Prompt="false" Command="false" Input="false">Version: ...</Line>
# So attributes (and their order) are not fixed: parse each element's own
# attribute string rather than assuming a shape. Console text escapes <, > and
# & as &lt; &gt; &amp;, which we unescape after capture.
_ELEMENT_RE = re.compile(r"<Line\b([^>]*)>(.*?)</Line>", re.S)
_NUM_RE = re.compile(r'Number="(\d+)"')
_PROMPT_RE = re.compile(r'<Line\b[^>]*Prompt="true"', re.S)


class ConsoleError(RuntimeError):
    """Raised when the REST console cannot be reached or rejects a call."""


class ConsoleResult:
    """The console's response to a single command.

    ``lines`` is an ordered list of ``(number, text)`` tuples, scoped to lines
    the server produced after the command was sent. The echoed command line and
    the completion prompt are filtered out, leaving only real output.
    """

    def __init__(self, command, lines, redacted_command=None):
        self.command = command
        self.lines = lines
        self.redacted_command = redacted_command if redacted_command is not None else command

    @property
    def text(self):
        return "\n".join(t for _, t in self.lines).rstrip("\n")


def resolve_creds(url=None, user=None, password=None):
    """Resolve endpoint and credentials, CLI args overriding environment."""
    base = (url or os.environ.get("OPENSIM_CONSOLE_URL", DEFAULT_URL)).rstrip("/")
    u = user or os.environ.get("OPENSIM_CONSOLE_USER", "")
    p = password or os.environ.get("OPENSIM_CONSOLE_PASS", "")
    return base, u, p


def parse_lines(xml):
    """Parse console XML into ``(number, text, is_prompt, is_input)`` tuples."""
    out = []
    for attrs, text in _ELEMENT_RE.findall(xml):
        m = _NUM_RE.search(attrs)
        if not m:
            continue
        out.append(
            (
                int(m.group(1)),
                html.unescape(text),
                'Prompt="true"' in attrs,
                'Input="true"' in attrs,
            )
        )
    return out


class OpenSimConsole:
    """A thin client for one OpenSimulator REST console session lifetime."""

    def __init__(self, url=None, user=None, password=None, timeout=30.0):
        self.base, self.user, self.password = resolve_creds(url, user, password)
        self.timeout = timeout

    # -- low-level HTTP -----------------------------------------------------
    def _req(self, path, data=None):
        url = self.base + path
        headers = {}
        if self.user and self.password:
            raw = base64.b64encode(
                ("%s:%s" % (self.user, self.password)).encode("utf-8")
            ).decode("ascii")
            headers["Authorization"] = "Basic " + raw
        if data is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            raise ConsoleError(
                "OpenSim console rejected the request (HTTP %s) at %s"
                % (exc.code, url)
            ) from exc
        except urllib.error.URLError as exc:
            raise ConsoleError(
                "Cannot reach the OpenSim console at %s: %s"
                % (self.base, exc.reason)
            ) from exc
        except TimeoutError as exc:
            raise ConsoleError(
                "Timed out talking to the OpenSim console at %s: %s"
                % (self.base, exc)
            ) from exc

    def _start_session(self):
        if not self.user or not self.password:
            raise ConsoleError(
                "OPENSIM_CONSOLE_USER / OPENSIM_CONSOLE_PASS are not set. "
                "Export them, or pass --user/--password, then retry."
            )
        body = urllib.parse.urlencode(
            {"USER": self.user, "PASS": self.password}
        ).encode("utf-8")
        xml = self._req("/StartSession/", body)
        match = re.search(r"<SessionID>([^<]+)</SessionID>", xml)
        if not match:
            raise ConsoleError(
                "No SessionID in StartSession response: %r" % xml[:200]
            )
        return match.group(1)

    def _read_responses(self, sid):
        return self._req("/ReadResponses/" + sid + "/")

    # -- session-level command --------------------------------------------
    def run(self, command, redacted_command=None, settle=0.25, timeout=20.0):
        """Send one console command and return its buffered response lines."""
        sid = self._start_session()

        # Prime the last-seen line number so we only return what this command
        # produced, not the session's pre-existing output.
        primed = parse_lines(self._read_responses(sid))
        last = max((n for n, _, _, _ in primed), default=0)

        body = urllib.parse.urlencode(
            {"ID": sid, "COMMAND": command}
        ).encode("utf-8")
        self._req("/SessionCommand/", body)

        # Console commands are asynchronous: poll until the server emits the
        # completion prompt (Prompt="true") or the timeout elapses. ReadResponses
        # is a long-polling, incremental endpoint -- each poll returns only lines
        # produced since the previous poll -- so accumulate every poll's lines
        # rather than keeping just the last response.
        deadline = time.time() + timeout
        collected = []
        prompt_seen = False
        while True:
            if settle:
                time.sleep(settle)
            raw = self._read_responses(sid)
            collected.extend(parse_lines(raw))
            if _PROMPT_RE.search(raw):
                prompt_seen = True
                break
            if time.time() > deadline:
                break

        if not prompt_seen:
            shown = redacted_command if redacted_command is not None else command
            raise ConsoleError(
                "Timed out after %.1fs waiting for the console prompt after "
                "command %r" % (timeout, shown)
            )

        lines = [
            (n, t)
            for n, t, is_prompt, is_input in collected
            if n > last and not is_prompt and not is_input
        ]
        return ConsoleResult(
            command=command, redacted_command=redacted_command, lines=lines
        )
