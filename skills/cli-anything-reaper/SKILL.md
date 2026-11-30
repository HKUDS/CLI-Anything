# REAPER CLI Skill

## Overview

`cli-anything-reaper` is an agent-native CLI harness for REAPER DAW. It provides full project management, track editing, media item control, FX chain management, markers/regions, and live transport control via REAPER's HTTP API.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=reaper/agent-harness
```

## Quick Start

```bash
# Create a new project
cli-anything-reaper project new --name "My Session" --bpm 140 --time-sig 4/4

# Add tracks
cli-anything-reaper track add --name "Kick" --type audio
cli-anything-reaper track add --name "Bass" --type audio

# Add media items
cli-anything-reaper item add 0 --source kick.wav --position 0.0 --length 0.5
cli-anything-reaper item add 1 --source bass.wav --position 0.0

# Add FX
cli-anything-reaper fx add 0 --name "ReaComp" --type native
cli-anything-reaper fx param 0 0 --param threshold --value -18

# Add markers
cli-anything-reaper marker add --name "Intro" --position 0.0
cli-anything-reaper marker region --name "Verse 1" --start 8.0 --end 24.0

# Save project
cli-anything-reaper project save my_session.json

# Connect to live REAPER (enable HTTP server in REAPER Preferences)
cli-anything-reaper connect --url http://localhost:8080
cli-anything-reaper transport play
cli-anything-reaper transport stop
```

## Command Reference

### project

| Command | Description |
|---------|-------------|
| `project new [--name] [--bpm] [--time-sig] [--sample-rate]` | Create new project |
| `project open PATH` | Open JSON project file |
| `project save [PATH]` | Save project to JSON |
| `project info` | Show project summary |
| `project status` | Show session status |
| `project close` | Close current project |
| `project undo` | Undo last change |
| `project redo` | Redo undone change |
| `project history` | List undo history |
| `project bpm VALUE` | Set project BPM |
| `project time-sig N/D` | Set time signature |

### track

| Command | Description |
|---------|-------------|
| `track list` | List all tracks |
| `track add [--name] [--type audio\|midi\|bus\|folder] [--volume] [--pan] [--color]` | Add track |
| `track remove TRACK_ID` | Remove track |
| `track rename TRACK_ID NAME` | Rename track |
| `track mute TRACK_ID [--off]` | Mute/unmute track |
| `track solo TRACK_ID [--off]` | Solo/unsolo track |
| `track arm TRACK_ID [--off]` | Arm/disarm for recording |
| `track volume TRACK_ID VALUE` | Set volume (0.0-4.0, 1.0=0dB) |
| `track pan TRACK_ID VALUE` | Set pan (-1.0=L, 0=C, 1.0=R) |
| `track color TRACK_ID COLOR` | Set color (name or #RRGGBB) |

### item

| Command | Description |
|---------|-------------|
| `item list [TRACK_ID]` | List media items |
| `item add TRACK_ID --source FILE [--position] [--length] [--name] [--volume]` | Add item |
| `item remove ITEM_ID` | Remove item |
| `item move ITEM_ID POSITION` | Move item (seconds) |
| `item length ITEM_ID LENGTH` | Set item length |
| `item volume ITEM_ID VALUE` | Set item volume |
| `item mute ITEM_ID [--off]` | Mute/unmute item |
| `item loop ITEM_ID [--off]` | Enable/disable loop |
| `item fade ITEM_ID [--in SEC] [--out SEC]` | Set fades |
| `item split ITEM_ID POSITION` | Split item at position |

### fx

| Command | Description |
|---------|-------------|
| `fx list TRACK_ID` | List FX on track |
| `fx add TRACK_ID --name NAME [--type vst\|vst3\|js\|native\|au\|clap] [--preset]` | Add FX |
| `fx remove TRACK_ID FX_ID` | Remove FX |
| `fx enable TRACK_ID FX_ID [--off]` | Enable/bypass FX |
| `fx param TRACK_ID FX_ID --param NAME --value VALUE` | Set FX parameter |
| `fx preset TRACK_ID FX_ID PRESET_NAME` | Load FX preset |
| `fx move TRACK_ID FX_ID INDEX` | Reorder FX in chain |

### marker

| Command | Description |
|---------|-------------|
| `marker list` | List markers and regions |
| `marker add --name NAME --position POS [--color]` | Add marker |
| `marker region --name NAME --start POS --end POS [--color]` | Add region |
| `marker remove MARKER_ID` | Remove marker/region |
| `marker rename MARKER_ID NAME` | Rename marker/region |
| `marker move MARKER_ID POSITION` | Move marker |

### transport (requires live REAPER)

Enable REAPER's HTTP server: `Preferences > Control/OSC/Web > Web browser interface`

| Command | Description |
|---------|-------------|
| `transport play` | Start playback |
| `transport stop` | Stop |
| `transport pause` | Toggle pause |
| `transport record` | Start recording |
| `transport goto-start` | Jump to start |
| `transport loop` | Toggle loop mode |
| `transport action ACTION_ID` | Run any REAPER action by ID |
| `transport tracks` | Fetch live track list |

### render

| Command | Description |
|---------|-------------|
| `render config [--output] [--format wav\|mp3\|flac\|ogg\|aiff\|mp4] [--sample-rate] [--bit-depth 16\|24\|32] [--channels 1\|2] [--normalize] [--dither]` | Get/set render config |
| `render summary` | Show render config summary |

### other

| Command | Description |
|---------|-------------|
| `connect [--url URL] [--password PASSWORD]` | Connect to live REAPER |
| `repl` | Interactive REPL session |
| `version` | Show version |

## Flags

- `--json` — output machine-readable JSON (prefix all commands)
- `--reaper-url URL` — set REAPER HTTP URL (or set env `REAPER_URL`)

## Live REAPER Setup

1. Open REAPER
2. Go to `Preferences > Control/OSC/Web`
3. Click `Add` → select `Web browser interface`
4. Set port to `8080` (default)
5. Enable and close preferences
6. Run: `cli-anything-reaper connect --url http://localhost:8080`

## Project Format

Projects are stored as JSON files (`.json`). Import/export to RPP is planned for a future version.

## Notes

- Track IDs and item IDs are assigned sequentially starting from 0
- Volume: 0.0 = silent, 1.0 = 0 dB, 2.0 = +6 dB
- Pan: -1.0 = hard left, 0.0 = center, 1.0 = hard right
- Positions and lengths are in seconds
- The `--json` flag must come before the subcommand: `cli-anything-reaper --json track list`
