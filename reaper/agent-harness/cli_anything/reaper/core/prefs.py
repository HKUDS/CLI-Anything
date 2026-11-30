"""REAPER CLI - Preferences module (reads/writes reaper.ini).

Finds and modifies REAPER's configuration file directly.
Focus on audio latency settings (ASIO, buffer size, sample rate).
"""

import os
import sys
import shutil
from configparser import RawConfigParser
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# reaper.ini location
# ---------------------------------------------------------------------------

def find_reaper_ini() -> Optional[str]:
    """Return path to reaper.ini or None if not found."""
    candidates: List[str] = []

    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "")
        candidates += [
            os.path.join(appdata, "REAPER", "reaper.ini"),
            r"C:\Program Files\REAPER (x64)\reaper.ini",
            r"C:\Program Files\REAPER\reaper.ini",
        ]
    elif sys.platform == "darwin":
        home = os.path.expanduser("~")
        candidates += [
            os.path.join(home, "Library", "Application Support", "REAPER", "reaper.ini"),
        ]
    else:
        home = os.path.expanduser("~")
        candidates += [
            os.path.join(home, ".config", "REAPER", "reaper.ini"),
        ]

    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def default_ini_path() -> str:
    """Return the default expected path for reaper.ini on this platform."""
    if sys.platform == "win32":
        return os.path.join(os.environ.get("APPDATA", ""), "REAPER", "reaper.ini")
    elif sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/REAPER/reaper.ini")
    return os.path.expanduser("~/.config/REAPER/reaper.ini")


# ---------------------------------------------------------------------------
# INI reader / writer
# ---------------------------------------------------------------------------

REAPER_SECTION = "reaper"


class ReaperIni:
    """Read and write REAPER's reaper.ini file."""

    def __init__(self, path: Optional[str] = None):
        self.path = path or find_reaper_ini()
        if self.path is None:
            self.path = default_ini_path()
            self._exists = False
        else:
            self._exists = os.path.isfile(self.path)
        self._parser = RawConfigParser()
        self._parser.optionxform = str  # preserve case
        if self._exists:
            self._load()

    def _load(self) -> None:
        """Load the ini file, adding a fake section header if needed."""
        with open(self.path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        # Ensure the file has a [reaper] section header
        if not content.lstrip().startswith("["):
            content = f"[{REAPER_SECTION}]\n" + content
        self._parser.read_string(content)

    def _ensure_section(self) -> None:
        if not self._parser.has_section(REAPER_SECTION):
            self._parser.add_section(REAPER_SECTION)

    def get(self, key: str, section: str = REAPER_SECTION, fallback: Any = None) -> Any:
        self._ensure_section()
        return self._parser.get(section, key, fallback=fallback)

    def set(self, key: str, value: Any, section: str = REAPER_SECTION) -> None:
        self._ensure_section()
        self._parser.set(section, key, str(value))

    def save(self, backup: bool = True) -> str:
        """Write changes back to reaper.ini. Creates a backup first."""
        if backup and self._exists:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            bak = self.path + f".bak_{ts}"
            shutil.copy2(self.path, bak)

        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)

        # Write without the section header if the original had none
        import io
        buf = io.StringIO()
        self._parser.write(buf)
        content = buf.getvalue()

        # Remove the [reaper] header line if original was headerless
        lines = content.splitlines(keepends=True)
        if lines and lines[0].strip().lower() == f"[{REAPER_SECTION}]":
            if not self._exists:  # new file - keep header
                pass
            else:
                # Check if original had header
                with open(self.path, "r", encoding="utf-8", errors="replace") as f:
                    orig = f.read()
                if not orig.lstrip().startswith("["):
                    lines = lines[1:]  # strip our injected header
                content = "".join(lines)

        with open(self.path, "w", encoding="utf-8") as f:
            f.write(content)

        self._exists = True
        return self.path

    def as_dict(self, section: str = REAPER_SECTION) -> Dict[str, str]:
        self._ensure_section()
        return dict(self._parser.items(section))


# ---------------------------------------------------------------------------
# Audio settings
# ---------------------------------------------------------------------------

AUDIO_SYSTEMS = {
    "asio": "ASIO",
    "waveout": "WaveOut",
    "directsound": "DirectSound",
    "wdm": "WDM/KS",
    "wasapi": "WASAPI",
    "coreaudio": "CoreAudio",
}

VALID_BUFFER_SIZES = [32, 64, 96, 128, 192, 256, 384, 512, 768, 1024, 2048, 4096]
VALID_SAMPLE_RATES = [22050, 44100, 48000, 88200, 96000, 176400, 192000]
VALID_THREAD_PRIORITIES = {
    0: "Normal",
    1: "Above Normal",
    2: "High",
    3: "Very High",
    4: "Time Critical (highest)",
}


def get_audio_settings(ini: ReaperIni) -> Dict[str, Any]:
    """Read current audio settings from reaper.ini."""
    buf_raw = ini.get("asio_nbufs") or ini.get("audiobufsize") or "512"
    try:
        buf = int(buf_raw)
    except ValueError:
        buf = 512

    sr_raw = ini.get("srate") or "44100"
    try:
        sr = int(sr_raw)
    except ValueError:
        sr = 44100

    pri_raw = ini.get("audiothreadpri") or "2"
    try:
        pri = int(pri_raw)
    except ValueError:
        pri = 2

    return {
        "ini_path": ini.path,
        "ini_exists": ini._exists,
        "audio_system": ini.get("audiosystem", fallback="(not set)"),
        "asio_device": ini.get("asiodevice", fallback="(not set)"),
        "buffer_size": buf,
        "sample_rate": sr,
        "input_latency_offset": float(ini.get("asio_inputlatency") or "0"),
        "output_latency_offset": float(ini.get("asio_outputlatency") or "0"),
        "thread_priority": pri,
        "thread_priority_name": VALID_THREAD_PRIORITIES.get(pri, "Unknown"),
        "latency_ms": _calc_latency(buf, sr),
        "roundtrip_ms": _calc_latency(buf, sr) * 2,
    }


def set_audio_system(ini: ReaperIni, system: str) -> None:
    sys_normalized = system.lower().replace("/", "").replace("-", "")
    if sys_normalized in AUDIO_SYSTEMS:
        value = AUDIO_SYSTEMS[sys_normalized]
    else:
        value = system  # allow raw string
    ini.set("audiosystem", value)


def set_asio_device(ini: ReaperIni, device: str) -> None:
    ini.set("asiodevice", device)
    ini.set("audiosystem", "ASIO")


def set_buffer_size(ini: ReaperIni, size: int) -> None:
    if size not in VALID_BUFFER_SIZES:
        close = min(VALID_BUFFER_SIZES, key=lambda x: abs(x - size))
        raise ValueError(
            f"Buffer size {size} is non-standard. "
            f"Valid sizes: {', '.join(map(str, VALID_BUFFER_SIZES))}. "
            f"Closest: {close}"
        )
    ini.set("asio_nbufs", str(size))
    ini.set("audiobufsize", str(size))


def set_sample_rate(ini: ReaperIni, rate: int) -> None:
    if rate not in VALID_SAMPLE_RATES:
        raise ValueError(
            f"Sample rate {rate} not supported. "
            f"Valid rates: {', '.join(map(str, VALID_SAMPLE_RATES))}"
        )
    ini.set("srate", str(rate))


def set_thread_priority(ini: ReaperIni, priority: int) -> None:
    if priority not in VALID_THREAD_PRIORITIES:
        raise ValueError(
            f"Priority must be 0-4. "
            f"Options: {', '.join(f'{k}={v}' for k, v in VALID_THREAD_PRIORITIES.items())}"
        )
    ini.set("audiothreadpri", str(priority))


def set_latency_offsets(
    ini: ReaperIni,
    input_ms: Optional[float] = None,
    output_ms: Optional[float] = None,
) -> None:
    if input_ms is not None:
        ini.set("asio_inputlatency", str(input_ms))
    if output_ms is not None:
        ini.set("asio_outputlatency", str(output_ms))


# ---------------------------------------------------------------------------
# Latency presets
# ---------------------------------------------------------------------------

LATENCY_PRESETS = {
    "ultra-low": {"buffer_size": 64,  "label": "Ultra-low (~1.5ms) — may crackle"},
    "low":       {"buffer_size": 128, "label": "Low (~3ms) — good for playing live"},
    "medium":    {"buffer_size": 256, "label": "Medium (~6ms) — stable for most setups"},
    "safe":      {"buffer_size": 512, "label": "Safe (~12ms) — no dropouts"},
    "mixing":    {"buffer_size": 1024, "label": "Mixing (~23ms) — CPU-friendly"},
}


def apply_preset(ini: ReaperIni, preset_name: str, sample_rate: int = 44100) -> Dict[str, Any]:
    name = preset_name.lower()
    if name not in LATENCY_PRESETS:
        raise ValueError(
            f"Unknown preset '{preset_name}'. "
            f"Available: {', '.join(LATENCY_PRESETS)}"
        )
    p = LATENCY_PRESETS[name]
    set_buffer_size(ini, p["buffer_size"])
    set_sample_rate(ini, sample_rate)
    set_thread_priority(ini, 3 if name in ("ultra-low", "low") else 2)
    return {
        "preset": name,
        "buffer_size": p["buffer_size"],
        "sample_rate": sample_rate,
        "latency_ms": _calc_latency(p["buffer_size"], sample_rate),
        "roundtrip_ms": _calc_latency(p["buffer_size"], sample_rate) * 2,
        "label": p["label"],
    }


def list_presets(sample_rate: int = 44100) -> List[Dict[str, Any]]:
    return [
        {
            "name": name,
            "buffer_size": p["buffer_size"],
            "latency_ms": round(_calc_latency(p["buffer_size"], sample_rate), 2),
            "roundtrip_ms": round(_calc_latency(p["buffer_size"], sample_rate) * 2, 2),
            "label": p["label"],
        }
        for name, p in LATENCY_PRESETS.items()
    ]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _calc_latency(buffer_size: int, sample_rate: int) -> float:
    """One-way latency in ms."""
    return round(buffer_size / sample_rate * 1000, 2)


def latency_table(sample_rate: int = 44100) -> List[Dict[str, Any]]:
    """Return latency for all standard buffer sizes at given sample rate."""
    return [
        {
            "buffer_size": b,
            "latency_ms": round(_calc_latency(b, sample_rate), 2),
            "roundtrip_ms": round(_calc_latency(b, sample_rate) * 2, 2),
        }
        for b in VALID_BUFFER_SIZES
    ]
