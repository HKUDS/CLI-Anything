# OPENSIMULATOR — OpenSimulator Console Harness

Analysis and standard operating procedures for the `cli-anything-opensimulator`
harness.

## What the software does

OpenSimulator is an open-source 3D virtual world (grid) server compatible with
Second Life viewers. A single standalone instance runs a region server plus a
REST console. The console is the programmatic control surface: it accepts text
commands over HTTP and returns the server's response.

## Real backend and protocol

The backend is OpenSimulator's own REST console, enabled by launching the
simulator with `-console=rest` and setting `ConsoleUser` / `ConsolePass` under
the `[Network]` section of `OpenSim.ini`.

Protocol (discovered against a live 0.9.3.0 Nessie instance):

1. `POST /StartSession/` with `USER=...&PASS=...` -> XML containing a SessionID.
2. `GET /ReadResponses/<SessionID>/` -> `ConsoleSession` XML with `<Line>` rows.
3. `POST /SessionCommand/` with `ID=...&COMMAND=...` -> send a command.
4. Commands are asynchronous. Poll `ReadResponses` until a `<Line ... Prompt="true">`
   element appears; that line is the completion prompt.

`<Line>` attributes are not fixed. Startup log lines carry only
`Number/Level/Input`; command-response lines carry
`Number/Level/Prompt/Command/Input`. The parser reads each element's own
attribute string rather than assuming a shape. Console text escapes `<`, `>` and
`&` as `&lt;` `&gt;` `&amp;`; they are unescaped after capture.

## Client design

`utils/opensim_backend.py`:

- `OpenSimConsole.run(command)` -> `ConsoleResult(command, lines)`.
  - Starts a session, primes the last-seen line number, sends the command,
    polls for the prompt, then returns new lines with the echoed command and
    the prompt line filtered out.
- `resolve_creds()` resolves endpoint and credentials, CLI args overriding env.
- Credentials come only from `OPENSIM_CONSOLE_USER` / `OPENSIM_CONSOLE_PASS`;
  no hardcoded fallback. Missing credentials raise `ConsoleError`.

`core/commands.py` maps typed subcommands to console command strings. The
console is the source of truth for each string's meaning.

## Key console facts

- `show version` -> `Version: OpenSim 0.9.3.0 Nessie Release (SIM-0.3/0.8)`.
- `show regions` lists regions; the local standalone has `Ariadne Test Region`.
- `show users` / `show uptime` / `show stats` give grid and inventory stats.
- There is no console command that creates a prim from scratch. Prims are
  created by viewers or scripts; `show object ...`, `edit scale`, and
  `delete object id` inspect and mutate existing scene objects.
- Object query syntax (verified against the live 0.9.3.0 console):
  - `show object id <uuid>` (a bare `show object id` prints a *misleading*
    "Usage: show object uuid <uuid>", but the accepted keyword is `id`).
  - `show object name [--full] [--regex] <name>`.
  - `show object owner <OwnerID>`.
  - `show object pos <start> <end>` — vectors are angle-bracket `<x,y,z>`
    form, and there is NO literal `to` keyword despite the usage line reading
    "to"; the two vectors are space-separated.
  - `edit scale <prim name> <x> <y> <z>` (by name, not id).
  - `dump object id <UUID-or-localID>`; `delete object id <UUID-or-localID>`.
  - There is no "show objects" list-all command; the idiomatic full listing is
    `show object pos <0,0,0> <256,256,256>` over the region.

## Standard procedures

Start the server:

    cd ~/opensimulator/bin
    dotnet OpenSim.dll -console=rest

Export credentials (matches the `[Network]` section) and run:

    export OPENSIM_CONSOLE_URL=http://127.0.0.1:9000
    export OPENSIM_CONSOLE_USER=... OPENSIM_CONSOLE_PASS=...
    cli-anything-opensimulator server version

## Testing

Unit tests (`tests/test_core.py`) exercise the parser and credential resolution
offline. End-to-end tests (`tests/test_full_e2e.py`) talk to the live server
and fail loudly when it is absent. Full suite:

    pip install -e ".[dev]"
    pytest -v
