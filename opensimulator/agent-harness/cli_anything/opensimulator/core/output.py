"""Output formatting for console results."""

import json


def emit_result(result, json_mode):
    """Print a :class:`ConsoleResult` as text or as ``--json`` machine output.

    Text mode prints the server's response lines verbatim (skipping blank
    prompt fillers). JSON mode prints a structured object with the command that
    ran and every response line, so scripts can consume the output without
    parsing the console's ad-hoc text.
    """
    if json_mode:
        payload = {
            "command": result.redacted_command,
            "lines": [
                {"number": n, "text": t} for n, t in result.lines
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    printed = False
    for _, text in result.lines:
        if text.strip():
            print(text)
            printed = True
    if not printed:
        print("(no output)")
