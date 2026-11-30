"""REAPER CLI - Render configuration module."""

from typing import Any, Dict, Optional

FORMATS = ("wav", "mp3", "flac", "ogg", "aiff", "mp4")
BIT_DEPTHS = (16, 24, 32)
CHANNELS = (1, 2)
VALID_RATES = (22050, 44100, 48000, 88200, 96000, 176400, 192000)


def get_render_config(project: Dict[str, Any]) -> Dict[str, Any]:
    return dict(project.get("render", {}))


def set_render_config(
    project: Dict[str, Any],
    output_path: Optional[str] = None,
    fmt: Optional[str] = None,
    sample_rate: Optional[int] = None,
    bit_depth: Optional[int] = None,
    channels: Optional[int] = None,
    normalize: Optional[bool] = None,
    dither: Optional[bool] = None,
) -> Dict[str, Any]:
    render = project.setdefault("render", {})

    if output_path is not None:
        render["output_path"] = output_path
    if fmt is not None:
        if fmt not in FORMATS:
            raise ValueError(f"Format must be one of: {', '.join(FORMATS)}")
        render["format"] = fmt
    if sample_rate is not None:
        if sample_rate not in VALID_RATES:
            raise ValueError(f"Sample rate must be one of: {', '.join(str(r) for r in VALID_RATES)}")
        render["sample_rate"] = sample_rate
    if bit_depth is not None:
        if bit_depth not in BIT_DEPTHS:
            raise ValueError(f"Bit depth must be one of: {', '.join(str(b) for b in BIT_DEPTHS)}")
        render["bit_depth"] = bit_depth
    if channels is not None:
        if channels not in CHANNELS:
            raise ValueError("Channels must be 1 (mono) or 2 (stereo).")
        render["channels"] = channels
    if normalize is not None:
        render["normalize"] = normalize
    if dither is not None:
        render["dither"] = dither

    return dict(render)


def render_summary(project: Dict[str, Any]) -> str:
    """Return a human-readable render configuration summary."""
    r = project.get("render", {})
    out = r.get("output_path") or "(not set)"
    fmt = r.get("format", "wav").upper()
    sr = r.get("sample_rate", 44100)
    bd = r.get("bit_depth", 24)
    ch = "Stereo" if r.get("channels", 2) == 2 else "Mono"
    flags = []
    if r.get("normalize"):
        flags.append("normalize")
    if r.get("dither"):
        flags.append("dither")
    flag_str = f" [{', '.join(flags)}]" if flags else ""
    return f"{fmt} {sr}Hz {bd}-bit {ch} -> {out}{flag_str}"
