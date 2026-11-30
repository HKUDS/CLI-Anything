#!/usr/bin/env python3
"""REAPER CLI -- Agent-native command-line interface for REAPER DAW.

Manages REAPER projects, tracks, items, FX chains, markers, and rendering.
Works offline (JSON project model) and can connect to a live REAPER instance
via REAPER's built-in HTTP control surface.

Usage:
    # One-shot commands
    cli-anything-reaper project new --name "My Session" --bpm 140
    cli-anything-reaper track add --name "Kick" --type audio
    cli-anything-reaper item add 0 --source kick.wav --position 0.0
    cli-anything-reaper fx add 0 --name "ReaComp" --type native

    # Interactive REPL
    cli-anything-reaper repl

    # Connect to live REAPER
    cli-anything-reaper connect --url http://localhost:8080
    cli-anything-reaper transport play
"""

import sys
import os
import json
import shlex
import click
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cli_anything.reaper.core.session import Session
from cli_anything.reaper.core import project as proj_mod
from cli_anything.reaper.core import tracks as track_mod
from cli_anything.reaper.core import items as item_mod
from cli_anything.reaper.core import fx as fx_mod
from cli_anything.reaper.core import markers as marker_mod
from cli_anything.reaper.core import transport as transport_mod
from cli_anything.reaper.core import render as render_mod
from cli_anything.reaper.core import prefs as prefs_mod

_session: Optional[Session] = None
_json_output = False
_auto_save = False


def get_session() -> Session:
    global _session
    if _session is None:
        _session = Session()
    return _session


def _auto_save_project():
    """Auto-save project to its current path after a mutating command."""
    if not _auto_save:
        return
    sess = get_session()
    if sess.has_project() and sess.project_path:
        try:
            sess.save()
        except Exception:
            pass


def output(data, message: str = ""):
    if _json_output:
        click.echo(json.dumps(data, indent=2, default=str))
    else:
        if message:
            click.echo(message)
        if isinstance(data, dict):
            _print_dict(data)
        elif isinstance(data, list):
            _print_list(data)
        elif data is not None:
            click.echo(str(data))


def _print_dict(d: dict, indent: int = 0):
    prefix = "  " * indent
    for k, v in d.items():
        if isinstance(v, dict):
            click.echo(f"{prefix}{k}:")
            _print_dict(v, indent + 1)
        elif isinstance(v, list):
            click.echo(f"{prefix}{k}: [{len(v)} items]")
        else:
            click.echo(f"{prefix}{k}: {v}")


def _print_list(lst: list):
    if not lst:
        click.echo("(empty)")
        return
    for item in lst:
        if isinstance(item, dict):
            parts = []
            for k in ("id", "name", "type", "position", "source", "enabled"):
                if k in item:
                    parts.append(f"{k}={item[k]}")
            # extra info
            extras = []
            if item.get("muted"):
                extras.append("MUTED")
            if item.get("soloed"):
                extras.append("SOLO")
            if item.get("armed"):
                extras.append("ARM")
            if not item.get("enabled", True):
                extras.append("OFF")
            suffix = f"  [{', '.join(extras)}]" if extras else ""
            click.echo("  " + "  ".join(parts) + suffix)
        else:
            click.echo(f"  {item}")


# ---------------------------------------------------------------------------
# Root group
# ---------------------------------------------------------------------------

@click.group()
@click.option("--json", "json_out", is_flag=True, help="Output JSON instead of human-readable text.")
@click.option("--reaper-url", envvar="REAPER_URL", default=None, help="REAPER HTTP server URL.")
@click.option("--project", "project_file", envvar="REAPER_PROJECT", default=None,
              help="Project file to auto-load and auto-save (or set REAPER_PROJECT env var).")
@click.pass_context
def cli(ctx, json_out, reaper_url, project_file):
    """REAPER CLI -- Agent-native harness for REAPER DAW."""
    global _json_output, _auto_save
    _json_output = json_out
    ctx.ensure_object(dict)
    sess = get_session()
    if reaper_url:
        sess.reaper_url = reaper_url
    if project_file and not sess.has_project():
        _auto_save = True
        sess.project_path = project_file
        try:
            proj = proj_mod.open_project(project_file)
            sess.set_project(proj, project_file)
        except FileNotFoundError:
            pass  # Will be created on first save
    ctx.call_on_close(_auto_save_project)


# ---------------------------------------------------------------------------
# project
# ---------------------------------------------------------------------------

@cli.group()
def project():
    """Project management commands."""


@project.command("new")
@click.option("--name", default="Untitled", show_default=True, help="Project name.")
@click.option("--bpm", default=120.0, show_default=True, type=float, help="Tempo in BPM.")
@click.option("--time-sig", default="4/4", show_default=True, help="Time signature (e.g. 3/4).")
@click.option("--sample-rate", default=44100, show_default=True, type=int, help="Sample rate in Hz.")
def project_new(name, bpm, time_sig, sample_rate):
    """Create a new empty project."""
    try:
        num, denom = (int(x) for x in time_sig.split("/"))
    except ValueError:
        raise click.BadParameter("Time signature must be like '4/4'.", param_hint="--time-sig")
    sess = get_session()
    existing_path = sess.project_path  # preserve --project path if set
    proj = proj_mod.new_project(name, bpm, num, denom, sample_rate)
    sess.set_project(proj, existing_path)
    output(proj_mod.get_info(proj), f"Created project '{name}'")


@project.command("open")
@click.argument("path", type=click.Path())
def project_open(path):
    """Open a project JSON file."""
    sess = get_session()
    proj = proj_mod.open_project(path)
    sess.set_project(proj, path)
    output(proj_mod.get_info(proj), f"Opened '{path}'")


@project.command("save")
@click.argument("path", required=False, type=click.Path())
def project_save(path):
    """Save current project (JSON format)."""
    sess = get_session()
    saved = sess.save(path)
    output({"saved_to": saved}, f"Saved to '{saved}'")


@project.command("status")
def project_status():
    """Show session status."""
    output(get_session().status())


@project.command("info")
def project_info():
    """Show project info."""
    output(proj_mod.get_info(get_session().get_project()))


@project.command("close")
def project_close():
    """Close the current project."""
    get_session().set_project(None)
    click.echo("Project closed.")


@project.command("undo")
def project_undo():
    """Undo last change."""
    desc = get_session().undo()
    click.echo(f"Undid: {desc}")


@project.command("redo")
def project_redo():
    """Redo last undone change."""
    desc = get_session().redo()
    click.echo(f"Redid: {desc}")


@project.command("history")
def project_history():
    """Show undo history."""
    output(get_session().history())


@project.command("bpm")
@click.argument("value", type=float)
def project_bpm(value):
    """Set project BPM."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"set bpm {value}")
    proj_mod.set_bpm(proj, value)
    output({"bpm": value}, f"BPM set to {value}")


@project.command("time-sig")
@click.argument("value")
def project_time_sig(value):
    """Set time signature (e.g. '3/4')."""
    try:
        num, denom = (int(x) for x in value.split("/"))
    except ValueError:
        raise click.BadParameter("Format: NUM/DENOM (e.g. '3/4')")
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"set time sig {value}")
    proj_mod.set_time_signature(proj, num, denom)
    output({"time_sig": value}, f"Time signature set to {value}")


# ---------------------------------------------------------------------------
# track
# ---------------------------------------------------------------------------

@cli.group()
def track():
    """Track management commands."""


@track.command("list")
def track_list():
    """List all tracks."""
    output(track_mod.list_tracks(get_session().get_project()))


@track.command("add")
@click.option("--name", default=None, help="Track name.")
@click.option("--type", "track_type", default="audio",
              type=click.Choice(["audio", "midi", "bus", "folder"]), show_default=True)
@click.option("--volume", default=1.0, type=float, show_default=True)
@click.option("--pan", default=0.0, type=float, show_default=True)
@click.option("--color", default=None, help="Color name or hex (#RRGGBB).")
def track_add(name, track_type, volume, pan, color):
    """Add a new track."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot("add track")
    t = track_mod.add_track(proj, name, track_type, volume, pan, color)
    output(t, f"Added track {t['id']}: '{t['name']}'")


@track.command("remove")
@click.argument("track_id", type=int)
def track_remove(track_id):
    """Remove a track by ID."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"remove track {track_id}")
    t = track_mod.remove_track(proj, track_id)
    output(t, f"Removed track {track_id}: '{t['name']}'")


@track.command("rename")
@click.argument("track_id", type=int)
@click.argument("name")
def track_rename(track_id, name):
    """Rename a track."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"rename track {track_id}")
    track_mod.rename_track(proj, track_id, name)
    output({"track_id": track_id, "name": name}, f"Track {track_id} renamed to '{name}'")


@track.command("mute")
@click.argument("track_id", type=int)
@click.option("--off", is_flag=True, help="Unmute instead.")
def track_mute(track_id, off):
    """Mute or unmute a track."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"{'unmute' if off else 'mute'} track {track_id}")
    track_mod.set_mute(proj, track_id, not off)
    state = "unmuted" if off else "muted"
    click.echo(f"Track {track_id} {state}.")


@track.command("solo")
@click.argument("track_id", type=int)
@click.option("--off", is_flag=True)
def track_solo(track_id, off):
    """Solo or un-solo a track."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"{'unsolo' if off else 'solo'} track {track_id}")
    track_mod.set_solo(proj, track_id, not off)
    state = "un-soloed" if off else "soloed"
    click.echo(f"Track {track_id} {state}.")


@track.command("arm")
@click.argument("track_id", type=int)
@click.option("--off", is_flag=True)
def track_arm(track_id, off):
    """Arm or disarm a track for recording."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"{'disarm' if off else 'arm'} track {track_id}")
    track_mod.set_arm(proj, track_id, not off)
    state = "disarmed" if off else "armed"
    click.echo(f"Track {track_id} {state}.")


@track.command("volume")
@click.argument("track_id", type=int)
@click.argument("value", type=float)
def track_volume(track_id, value):
    """Set track volume (0.0-4.0, 1.0 = 0 dB)."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"track {track_id} volume {value}")
    track_mod.set_volume(proj, track_id, value)
    output({"track_id": track_id, "volume": value})


@track.command("pan")
@click.argument("track_id", type=int)
@click.argument("value", type=float)
def track_pan(track_id, value):
    """Set track pan (-1.0 = L, 0.0 = C, 1.0 = R)."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"track {track_id} pan {value}")
    track_mod.set_pan(proj, track_id, value)
    output({"track_id": track_id, "pan": value})


@track.command("color")
@click.argument("track_id", type=int)
@click.argument("color")
def track_color(track_id, color):
    """Set track color (name or #RRGGBB)."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"track {track_id} color {color}")
    track_mod.set_color(proj, track_id, color)
    output({"track_id": track_id, "color": color})


# ---------------------------------------------------------------------------
# item
# ---------------------------------------------------------------------------

@cli.group()
def item():
    """Media item management commands."""


@item.command("list")
@click.argument("track_id", required=False, type=int)
def item_list(track_id):
    """List media items (optionally filtered by track)."""
    output(item_mod.list_items(get_session().get_project(), track_id))


@item.command("add")
@click.argument("track_id", type=int)
@click.option("--source", required=True, help="Audio/MIDI source file path.")
@click.option("--position", default=0.0, type=float, show_default=True, help="Start position in seconds.")
@click.option("--length", default=None, type=float, help="Length in seconds (auto-detect if omitted).")
@click.option("--name", default=None, help="Item name (defaults to filename).")
@click.option("--volume", default=1.0, type=float, show_default=True)
def item_add(track_id, source, position, length, name, volume):
    """Add a media item to a track."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"add item to track {track_id}")
    it = item_mod.add_item(proj, track_id, source, position, length, name, volume)
    output(it, f"Added item {it['id']}: '{it['name']}' at {position}s on track {track_id}")


@item.command("remove")
@click.argument("item_id", type=int)
def item_remove(item_id):
    """Remove a media item by ID."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"remove item {item_id}")
    it = item_mod.remove_item(proj, item_id)
    output(it, f"Removed item {item_id}: '{it['name']}'")


@item.command("move")
@click.argument("item_id", type=int)
@click.argument("position", type=float)
def item_move(item_id, position):
    """Move item to a new position (seconds)."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"move item {item_id} to {position}")
    item_mod.move_item(proj, item_id, position)
    output({"item_id": item_id, "position": position})


@item.command("length")
@click.argument("item_id", type=int)
@click.argument("length", type=float)
def item_length(item_id, length):
    """Set item length in seconds."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"item {item_id} length {length}")
    item_mod.set_item_length(proj, item_id, length)
    output({"item_id": item_id, "length": length})


@item.command("volume")
@click.argument("item_id", type=int)
@click.argument("value", type=float)
def item_volume(item_id, value):
    """Set item volume (0.0-4.0, 1.0 = 0 dB)."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"item {item_id} volume {value}")
    item_mod.set_item_volume(proj, item_id, value)
    output({"item_id": item_id, "volume": value})


@item.command("mute")
@click.argument("item_id", type=int)
@click.option("--off", is_flag=True)
def item_mute(item_id, off):
    """Mute or unmute an item."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"{'unmute' if off else 'mute'} item {item_id}")
    item_mod.set_item_mute(proj, item_id, not off)
    click.echo(f"Item {item_id} {'unmuted' if off else 'muted'}.")


@item.command("loop")
@click.argument("item_id", type=int)
@click.option("--off", is_flag=True)
def item_loop(item_id, off):
    """Enable or disable looping on an item."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"item {item_id} loop {'off' if off else 'on'}")
    item_mod.set_item_loop(proj, item_id, not off)
    click.echo(f"Item {item_id} loop {'disabled' if off else 'enabled'}.")


@item.command("fade")
@click.argument("item_id", type=int)
@click.option("--in", "fade_in", default=None, type=float, help="Fade-in duration in seconds.")
@click.option("--out", "fade_out", default=None, type=float, help="Fade-out duration in seconds.")
def item_fade(item_id, fade_in, fade_out):
    """Set item fade-in and/or fade-out."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"item {item_id} fades")
    item_mod.set_item_fades(proj, item_id, fade_in, fade_out)
    output({"item_id": item_id, "fade_in": fade_in, "fade_out": fade_out})


@item.command("split")
@click.argument("item_id", type=int)
@click.argument("position", type=float)
def item_split(item_id, position):
    """Split an item at the given position (seconds)."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"split item {item_id} at {position}")
    new_item = item_mod.split_item(proj, item_id, position)
    output(new_item, f"Split item {item_id} at {position}s. New item ID: {new_item['id']}")


# ---------------------------------------------------------------------------
# fx
# ---------------------------------------------------------------------------

@cli.group()
def fx():
    """FX chain management commands."""


@fx.command("list")
@click.argument("track_id", type=int)
def fx_list(track_id):
    """List FX on a track."""
    output(fx_mod.list_fx(get_session().get_project(), track_id))


@fx.command("add")
@click.argument("track_id", type=int)
@click.option("--name", required=True, help="FX name (e.g. 'ReaComp', 'Fabfilter Pro-Q 3').")
@click.option("--type", "fx_type", default="vst",
              type=click.Choice(["vst", "vst3", "js", "native", "au", "clap"]), show_default=True)
@click.option("--preset", default=None, help="Preset name to load.")
def fx_add(track_id, name, fx_type, preset):
    """Add an FX plugin to a track."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"add fx '{name}' to track {track_id}")
    f = fx_mod.add_fx(proj, track_id, name, fx_type, preset)
    output(f, f"Added FX {f['id']}: '{name}' ({fx_type}) to track {track_id}")


@fx.command("remove")
@click.argument("track_id", type=int)
@click.argument("fx_id", type=int)
def fx_remove(track_id, fx_id):
    """Remove an FX from a track."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"remove fx {fx_id} from track {track_id}")
    f = fx_mod.remove_fx(proj, track_id, fx_id)
    output(f, f"Removed FX {fx_id}: '{f['name']}' from track {track_id}")


@fx.command("enable")
@click.argument("track_id", type=int)
@click.argument("fx_id", type=int)
@click.option("--off", is_flag=True)
def fx_enable(track_id, fx_id, off):
    """Enable or bypass an FX."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"{'bypass' if off else 'enable'} fx {fx_id} on track {track_id}")
    fx_mod.set_fx_enabled(proj, track_id, fx_id, not off)
    state = "bypassed" if off else "enabled"
    click.echo(f"FX {fx_id} on track {track_id} {state}.")


@fx.command("param")
@click.argument("track_id", type=int)
@click.argument("fx_id", type=int)
@click.option("--param", required=True, help="Parameter name.")
@click.option("--value", required=True, help="Parameter value.")
def fx_param(track_id, fx_id, param, value):
    """Set an FX parameter."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"fx {fx_id} param {param}={value}")
    # Try to coerce to float/int
    try:
        value = float(value) if "." in str(value) else int(value)
    except (ValueError, TypeError):
        pass
    fx_mod.set_fx_param(proj, track_id, fx_id, param, value)
    output({"track_id": track_id, "fx_id": fx_id, "param": param, "value": value})


@fx.command("preset")
@click.argument("track_id", type=int)
@click.argument("fx_id", type=int)
@click.argument("preset_name")
def fx_preset(track_id, fx_id, preset_name):
    """Set the preset for an FX."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"fx {fx_id} preset '{preset_name}'")
    fx_mod.set_fx_preset(proj, track_id, fx_id, preset_name)
    output({"track_id": track_id, "fx_id": fx_id, "preset": preset_name})


@fx.command("move")
@click.argument("track_id", type=int)
@click.argument("fx_id", type=int)
@click.argument("index", type=int)
def fx_move(track_id, fx_id, index):
    """Move FX to position INDEX in the chain."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"move fx {fx_id} to index {index}")
    fx_mod.move_fx(proj, track_id, fx_id, index)
    click.echo(f"FX {fx_id} moved to position {index}.")


# ---------------------------------------------------------------------------
# marker
# ---------------------------------------------------------------------------

@cli.group()
def marker():
    """Marker and region management commands."""


@marker.command("list")
def marker_list():
    """List all markers and regions."""
    output(marker_mod.list_markers(get_session().get_project()))


@marker.command("add")
@click.option("--name", required=True, help="Marker name.")
@click.option("--position", required=True, type=float, help="Position in seconds.")
@click.option("--color", default=None, help="Color (#RRGGBB).")
def marker_add(name, position, color):
    """Add a marker."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"add marker '{name}' at {position}")
    m = marker_mod.add_marker(proj, name, position, color)
    output(m, f"Added marker {m['id']}: '{name}' at {position}s")


@marker.command("region")
@click.option("--name", required=True, help="Region name.")
@click.option("--start", required=True, type=float, help="Start position in seconds.")
@click.option("--end", required=True, type=float, help="End position in seconds.")
@click.option("--color", default=None)
def marker_region(name, start, end, color):
    """Add a region."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"add region '{name}' {start}-{end}")
    r = marker_mod.add_region(proj, name, start, end, color)
    output(r, f"Added region {r['id']}: '{name}' [{start}s - {end}s]")


@marker.command("remove")
@click.argument("marker_id", type=int)
def marker_remove(marker_id):
    """Remove a marker or region by ID."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"remove marker {marker_id}")
    m = marker_mod.remove_marker(proj, marker_id)
    output(m, f"Removed marker/region {marker_id}")


@marker.command("rename")
@click.argument("marker_id", type=int)
@click.argument("name")
def marker_rename(marker_id, name):
    """Rename a marker or region."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"rename marker {marker_id}")
    marker_mod.rename_marker(proj, marker_id, name)
    output({"marker_id": marker_id, "name": name})


@marker.command("move")
@click.argument("marker_id", type=int)
@click.argument("position", type=float)
def marker_move(marker_id, position):
    """Move a marker to a new position."""
    sess = get_session()
    proj = sess.get_project()
    sess.snapshot(f"move marker {marker_id} to {position}")
    marker_mod.move_marker(proj, marker_id, position)
    output({"marker_id": marker_id, "position": position})


# ---------------------------------------------------------------------------
# transport (live REAPER control)
# ---------------------------------------------------------------------------

@cli.group()
def transport():
    """Live REAPER transport commands (requires REAPER HTTP server)."""


def _get_reaper_url() -> str:
    url = get_session().reaper_url or "http://localhost:8080"
    return url


def _get_reaper_password() -> Optional[str]:
    return get_session().reaper_password


@transport.command("play")
def transport_play():
    """Start playback."""
    result = transport_mod.run_action(_get_reaper_url(), "play", _get_reaper_password())
    output(result, "Playback started.")


@transport.command("stop")
def transport_stop():
    """Stop playback/recording."""
    result = transport_mod.run_action(_get_reaper_url(), "stop", _get_reaper_password())
    output(result, "Stopped.")


@transport.command("pause")
def transport_pause():
    """Toggle pause."""
    result = transport_mod.run_action(_get_reaper_url(), "pause", _get_reaper_password())
    output(result, "Paused/resumed.")


@transport.command("record")
def transport_record():
    """Start recording."""
    result = transport_mod.run_action(_get_reaper_url(), "record", _get_reaper_password())
    output(result, "Recording started.")


@transport.command("goto-start")
def transport_goto_start():
    """Jump to start of project."""
    result = transport_mod.run_action(_get_reaper_url(), "goto_start", _get_reaper_password())
    output(result, "Jumped to start.")


@transport.command("loop")
def transport_loop():
    """Toggle loop mode."""
    result = transport_mod.run_action(_get_reaper_url(), "loop_toggle", _get_reaper_password())
    output(result, "Loop toggled.")


@transport.command("action")
@click.argument("action_id", type=int)
def transport_action(action_id):
    """Run any REAPER action by command ID."""
    result = transport_mod.run_action_id(_get_reaper_url(), action_id, _get_reaper_password())
    output(result, f"Action {action_id} executed.")


@transport.command("tracks")
def transport_tracks():
    """Fetch live track list from REAPER."""
    client = transport_mod.ReaperHTTPClient(_get_reaper_url(), _get_reaper_password())
    output(client.get_tracks())


# ---------------------------------------------------------------------------
# render
# ---------------------------------------------------------------------------

@cli.group()
def render():
    """Render configuration commands."""


@render.command("config")
@click.option("--output", "output_path", default=None, help="Output file path.")
@click.option("--format", "fmt", default=None,
              type=click.Choice(["wav", "mp3", "flac", "ogg", "aiff", "mp4"]))
@click.option("--sample-rate", default=None, type=int)
@click.option("--bit-depth", default=None, type=click.Choice(["16", "24", "32"]))
@click.option("--channels", default=None, type=click.Choice(["1", "2"]))
@click.option("--normalize/--no-normalize", default=None)
@click.option("--dither/--no-dither", default=None)
def render_config(output_path, fmt, sample_rate, bit_depth, channels, normalize, dither):
    """Get or set render configuration."""
    sess = get_session()
    proj = sess.get_project()
    if any(v is not None for v in [output_path, fmt, sample_rate, bit_depth, channels, normalize, dither]):
        sess.snapshot("render config")
        cfg = render_mod.set_render_config(
            proj,
            output_path=output_path,
            fmt=fmt,
            sample_rate=sample_rate,
            bit_depth=int(bit_depth) if bit_depth else None,
            channels=int(channels) if channels else None,
            normalize=normalize,
            dither=dither,
        )
        output(cfg, f"Render: {render_mod.render_summary(proj)}")
    else:
        cfg = render_mod.get_render_config(proj)
        output(cfg, render_mod.render_summary(proj))


@render.command("summary")
def render_summary_cmd():
    """Show render configuration summary."""
    proj = get_session().get_project()
    click.echo(render_mod.render_summary(proj))


# ---------------------------------------------------------------------------
# connect
# ---------------------------------------------------------------------------

@cli.command("connect")
@click.option("--url", default="http://localhost:8080", show_default=True)
@click.option("--password", default=None)
def connect(url, password):
    """Connect to a live REAPER instance."""
    sess = get_session()
    sess.reaper_url = url
    sess.reaper_password = password
    client = transport_mod.ReaperHTTPClient(url, password)
    if client.ping():
        output({"url": url, "status": "connected"}, f"Connected to REAPER at {url}")
    else:
        output({"url": url, "status": "unreachable"},
               f"Warning: REAPER not reachable at {url}. URL saved for later.")


# ---------------------------------------------------------------------------
# version
# ---------------------------------------------------------------------------

@cli.command("version")
def version_cmd():
    """Show version."""
    from cli_anything.reaper import __version__
    click.echo(f"cli-anything-reaper {__version__}")


# ---------------------------------------------------------------------------
# repl
# ---------------------------------------------------------------------------

@cli.command("repl")
def repl():
    """Start interactive REPL session."""
    click.echo("REAPER CLI REPL. Type 'help' or a command. 'exit' to quit.")
    click.echo("Session state is preserved between commands.\n")
    while True:
        try:
            line = click.prompt("reaper", prompt_suffix="> ")
        except (EOFError, KeyboardInterrupt):
            click.echo("\nBye.")
            break
        line = line.strip()
        if not line:
            continue
        if line.lower() in ("exit", "quit", "q"):
            click.echo("Bye.")
            break
        if line.lower() == "help":
            click.echo(cli.get_help(click.Context(cli)))
            continue
        try:
            args = shlex.split(line)
            cli.main(args=args, standalone_mode=False)
        except SystemExit:
            pass
        except Exception as e:
            click.echo(f"Error: {e}", err=True)


# ---------------------------------------------------------------------------
# prefs
# ---------------------------------------------------------------------------

@cli.group()
def prefs():
    """REAPER preferences — read/write reaper.ini directly."""


def _open_ini(path: Optional[str] = None) -> prefs_mod.ReaperIni:
    ini = prefs_mod.ReaperIni(path)
    if not ini._exists:
        click.echo(
            f"Warning: reaper.ini not found at {ini.path}\n"
            "Settings will be written there when REAPER is first launched.",
            err=True,
        )
    return ini


@prefs.command("show")
@click.option("--ini", "ini_path", default=None, envvar="REAPER_INI",
              help="Path to reaper.ini (auto-detected if omitted).")
def prefs_show(ini_path):
    """Show current audio settings from reaper.ini."""
    ini = _open_ini(ini_path)
    output(prefs_mod.get_audio_settings(ini))


@prefs.command("set")
@click.option("--ini", "ini_path", default=None, envvar="REAPER_INI")
@click.option("--audio-system", default=None,
              type=click.Choice(["asio", "waveout", "directsound", "wdm", "wasapi", "coreaudio"],
                                case_sensitive=False),
              help="Audio system.")
@click.option("--asio-device", default=None,
              help="ASIO driver name (e.g. 'ASIO4ALL v2'). Sets audio-system to ASIO automatically.")
@click.option("--buffer-size", default=None, type=int,
              help=f"Buffer size in samples. Valid: {', '.join(map(str, prefs_mod.VALID_BUFFER_SIZES))}")
@click.option("--sample-rate", default=None, type=int,
              help=f"Sample rate in Hz. Valid: {', '.join(map(str, prefs_mod.VALID_SAMPLE_RATES))}")
@click.option("--thread-priority", default=None, type=click.IntRange(0, 4),
              help="Audio thread priority 0-4 (4=highest). Recommended: 3 for low latency.")
@click.option("--input-latency", default=None, type=float,
              help="Manual input latency offset in ms.")
@click.option("--output-latency", default=None, type=float,
              help="Manual output latency offset in ms.")
@click.option("--no-backup", is_flag=True, default=False,
              help="Skip backup of reaper.ini before writing.")
def prefs_set(ini_path, audio_system, asio_device, buffer_size, sample_rate,
              thread_priority, input_latency, output_latency, no_backup):
    """Set audio settings in reaper.ini."""
    ini = _open_ini(ini_path)

    changed = []
    if asio_device:
        prefs_mod.set_asio_device(ini, asio_device)
        changed.append(f"asio_device={asio_device}")
    if audio_system:
        prefs_mod.set_audio_system(ini, audio_system)
        changed.append(f"audio_system={audio_system.upper()}")
    if buffer_size is not None:
        prefs_mod.set_buffer_size(ini, buffer_size)
        changed.append(f"buffer_size={buffer_size}")
    if sample_rate is not None:
        prefs_mod.set_sample_rate(ini, sample_rate)
        changed.append(f"sample_rate={sample_rate}")
    if thread_priority is not None:
        prefs_mod.set_thread_priority(ini, thread_priority)
        changed.append(f"thread_priority={thread_priority}")
    if input_latency is not None or output_latency is not None:
        prefs_mod.set_latency_offsets(ini, input_latency, output_latency)
        if input_latency is not None:
            changed.append(f"input_latency={input_latency}ms")
        if output_latency is not None:
            changed.append(f"output_latency={output_latency}ms")

    if not changed:
        raise click.UsageError("No settings specified. Use --help to see options.")

    saved = ini.save(backup=not no_backup)
    result = prefs_mod.get_audio_settings(ini)
    result["changes"] = changed
    result["saved_to"] = saved
    output(result, f"Saved {len(changed)} change(s) to {saved}")
    if buffer_size or sample_rate:
        sr = result["sample_rate"]
        buf = result["buffer_size"]
        lat = prefs_mod._calc_latency(buf, sr)
        click.echo(f"  Latency: {lat}ms one-way, {lat*2:.1f}ms round-trip at {sr}Hz / {buf} samples")
    click.echo("  Restart REAPER for changes to take effect.")


@prefs.command("asio4all")
@click.option("--ini", "ini_path", default=None, envvar="REAPER_INI")
@click.option("--buffer-size", default=256, show_default=True, type=int)
@click.option("--sample-rate", default=44100, show_default=True, type=int)
@click.option("--no-backup", is_flag=True, default=False)
def prefs_asio4all(ini_path, buffer_size, sample_rate, no_backup):
    """Quick setup for ASIO4ALL (sets driver, buffer, sample rate, thread priority)."""
    ini = _open_ini(ini_path)
    prefs_mod.set_asio_device(ini, "ASIO4ALL v2")
    prefs_mod.set_buffer_size(ini, buffer_size)
    prefs_mod.set_sample_rate(ini, sample_rate)
    prefs_mod.set_thread_priority(ini, 3)
    saved = ini.save(backup=not no_backup)
    result = prefs_mod.get_audio_settings(ini)
    lat = prefs_mod._calc_latency(buffer_size, sample_rate)
    output(result, (
        f"ASIO4ALL configured:\n"
        f"  Driver: ASIO4ALL v2\n"
        f"  Buffer: {buffer_size} samples @ {sample_rate}Hz\n"
        f"  Latency: {lat}ms one-way, {lat*2:.1f}ms round-trip\n"
        f"  Saved to: {saved}\n"
        f"  Restart REAPER for changes to take effect."
    ))


@prefs.command("preset")
@click.argument("name", type=click.Choice(list(prefs_mod.LATENCY_PRESETS), case_sensitive=False))
@click.option("--ini", "ini_path", default=None, envvar="REAPER_INI")
@click.option("--sample-rate", default=44100, show_default=True, type=int)
@click.option("--no-backup", is_flag=True, default=False)
def prefs_preset(name, ini_path, sample_rate, no_backup):
    """Apply a latency preset (ultra-low / low / medium / safe / mixing)."""
    ini = _open_ini(ini_path)
    result = prefs_mod.apply_preset(ini, name, sample_rate)
    ini.save(backup=not no_backup)
    output(result, (
        f"Preset '{name}' applied:\n"
        f"  {result['label']}\n"
        f"  Buffer: {result['buffer_size']} samples  "
        f"Latency: {result['latency_ms']}ms / {result['roundtrip_ms']}ms round-trip\n"
        f"  Restart REAPER for changes to take effect."
    ))


@prefs.command("presets")
@click.option("--sample-rate", default=44100, show_default=True, type=int)
def prefs_presets(sample_rate):
    """List available latency presets with estimated latency."""
    output(prefs_mod.list_presets(sample_rate))


@prefs.command("latency-table")
@click.option("--sample-rate", default=44100, show_default=True, type=int)
def prefs_latency_table(sample_rate):
    """Show latency for all buffer sizes at given sample rate."""
    table = prefs_mod.latency_table(sample_rate)
    if _json_output:
        output(table)
    else:
        click.echo(f"{'Buffer':>8}  {'One-way':>10}  {'Round-trip':>12}")
        click.echo("-" * 36)
        for row in table:
            click.echo(
                f"{row['buffer_size']:>8}  "
                f"{row['latency_ms']:>8.2f}ms  "
                f"{row['roundtrip_ms']:>10.2f}ms"
            )


def main():
    cli()


if __name__ == "__main__":
    main()
