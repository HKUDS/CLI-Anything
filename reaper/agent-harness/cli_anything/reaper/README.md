# cli-anything-reaper

Agent-native CLI harness for [REAPER](https://www.reaper.fm/) DAW.

Manage REAPER projects, tracks, media items, FX chains, markers/regions, and rendering — all from the command line. Works offline (JSON project model) and can connect to a live REAPER instance via its built-in HTTP control surface.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=reaper/agent-harness
```

## Quick Start

```bash
cli-anything-reaper project new --name "My Session" --bpm 140
cli-anything-reaper track add --name "Drums" --type audio
cli-anything-reaper item add 0 --source kick.wav --position 0.0 --length 0.5
cli-anything-reaper fx add 0 --name "ReaComp" --type native
cli-anything-reaper marker add --name "Intro" --position 0.0
cli-anything-reaper project save session.json

# Live control (enable HTTP server in REAPER Preferences first)
cli-anything-reaper connect --url http://localhost:8080
cli-anything-reaper transport play
```

See `SKILL.md` for the full command reference.
