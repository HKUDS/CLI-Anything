---
name: cli-anything-opensimulator
description: >-
  Stateful CLI for the OpenSimulator REST console. Start, inspect and manage an
  OpenSimulator grid: server status/version/uptime, regions, objects, terrain,
  users, scripts, OAR/IAR archives, runtime config, and raw console commands.
  Use when an agent must drive a running OpenSimulator server from the shell.
version: 0.1.0
entrypoint: cli-anything-opensimulator
---

# OpenSimulator Console Harness

`cli-anything-opensimulator` wraps a running OpenSimulator server's REST console
(started with `-console=rest`) into typed subcommands with `--json` output and an
interactive REPL. Agents and operators use it to start, inspect and manage a grid
from the shell without opening a viewer.

## Setup

    cd opensimulator/agent-harness
    pip install -e .

    export OPENSIM_CONSOLE_URL=http://127.0.0.1:9000
    export OPENSIM_CONSOLE_USER=<console-user>   # OpenSim.ini [Network] ConsoleUser
    export OPENSIM_CONSOLE_PASS=<console-pass>   # OpenSim.ini [Network] ConsolePass

## Command groups

### server — status and lifecycle

    server ping        # reachability check
    server version     # "show version"
    server info        # "show info"
    server uptime      # "show uptime"
    server stats       # "show stats"
    server scene       # "show scene"
    server log-level get   # get runtime log level
    server log-level set <level>
    server shutdown [--yes]

### region — region management

    region list                        # "show regions"
    region show <name>                 # "show region <name>"
    region create <name> <xml> [--estate <estate>]
    region delete <name>
    region restart <name>

### object — scene-object inspection and editing

    object show --id <uuid> | --name <name> | --owner <uuid> | --pos <v1> <v2>
    object part --id <uuid-or-local-id> | --name <name>
    object edit-scale <prim-name> <x> <y> <z>
    object delete <uuid-or-local-id>
    object dump <uuid-or-local-id>

Note: the console has no command that creates a prim from scratch; prims are
created by viewers or scripts. This group inspects, edits and deletes objects.

### terrain — terrain heightfield editing

    terrain show | stats | revert
    terrain fill <height>
    terrain elevate <amount> | lower <amount> | multiply <factor>
    terrain load-tile <file> <x> <y> [--size_x N --size_y N]
    terrain save-tile <file> <x> <y> [--size_x N --size_y N]

### user — grid user administration

    user list                          # "show users"
    user alert <first> <last> <message>
    user kick <first> <last> <reason>
    user teleport <avatar-uuid> <x> <y> <z>

### script — script engine control

    script show | start | stop
    script start-one <item-name> | stop-one <item-name>

### archive — OAR / IAR import-export

    archive save-oar <file> [--no-assets]
    archive load-oar <file> [--merge] [--skip-assets]
    archive save-iar <first> <last> <inventory-path> [--password <p>] <file>
    archive load-iar <first> <last> <inventory-path> [--merge] [--password <p>] <file>

### config — runtime simulator configuration

    config show [<section>]
    config get <section> <key>
    config set <section> <key> <value>

### monitor — server monitoring

    monitor report

### exec — raw escape hatch

    exec "<any console command string>"

## Output

Append `--json` to any invocation for structured machine output:

    cli-anything-opensimulator --json region list

With no subcommand the harness drops into a stateful REPL (`opensim>` prompt)
that keeps one console session and passes typed lines straight to the server.

## Backend and pitfalls

- The backend speaks the REST console protocol directly: StartSession,
  ReadResponses, SessionCommand, then polls ReadResponses until the completion
  prompt (`Prompt="true"`) arrives. Commands are asynchronous; do not assume a
  fixed settle delay is enough alone.
- Credentials come only from `OPENSIM_CONSOLE_USER` / `OPENSIM_CONSOLE_PASS`.
  There is no hardcoded fallback; an unset credential raises a clear error.
- `--json` output redacts the `save-iar` / `load-iar` password (shown as `***`)
  so a credential never leaks into the recorded command string.
- Console text escapes `<`, `>` and `&` as entities; the parser unescapes them.
- The console has no command that creates a prim from scratch. Objects are
  inspected/edited/deleted here and created by viewers or scripts.

See `OPENSIMULATOR.md` for the full command reference and design notes.
