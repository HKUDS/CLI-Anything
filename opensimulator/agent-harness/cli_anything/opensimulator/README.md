# OpenSimulator CLI Harness

Stateful command-line interface to a running OpenSimulator server's REST
console. This is the "opensimulator" entry of the CLI-Anything matrix.

The real backend is OpenSimulator's own REST console (`-console=rest`). The
harness wraps it into typed subcommands with `--json` output and an interactive
REPL.

## Install

    cd opensimulator/agent-harness
    pip install -e .

## Configure

    export OPENSIM_CONSOLE_URL=http://127.0.0.1:9000
    export OPENSIM_CONSOLE_USER=<console-user>      # [Network] ConsoleUser in OpenSim.ini
    export OPENSIM_CONSOLE_PASS=<console-pass>      # [Network] ConsolePass in OpenSim.ini

The server must be running with the REST console enabled:

    cd ~/opensimulator/bin
    dotnet OpenSim.dll -console=rest

## Usage

Run a single command:

    cli-anything-opensimulator server version
    cli-anything-opensimulator region list
    cli-anything-opensimulator --json user list

Drop into the interactive REPL (no subcommand):

    cli-anything-opensimulator
    opensim> show regions
    opensim> show uptime
    opensim> exit

## Command groups

| Group    | What it drives                                   |
|----------|--------------------------------------------------|
| server   | version, info, uptime, stats, scene, log-level, shutdown |
| region   | list, show, create, delete, restart              |
| object   | show, part, edit-scale, delete, dump             |
| terrain  | show, stats, fill, elevate, lower, multiply, load/save-tile, revert |
| user     | list, alert, kick, teleport                      |
| script   | show, start, stop, start-one, stop-one           |
| archive  | save/load OAR and IAR                            |
| config   | show, get, set                                   |
| monitor  | report                                           |
| exec     | run any raw console command string               |

## Notes

The console has no command that creates a prim from scratch: prims are created
by viewers or scripts; this harness inspects, edits and deletes them.

## Tests

    pip install -e ".[dev]"
    export OPENSIM_CONSOLE_USER=... OPENSIM_CONSOLE_PASS=...
    pytest -v
