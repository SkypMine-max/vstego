"""
vstego.audioio
~~~~~~~~~~~~~~
Audio carrier I/O via ffmpeg. Samples are decoded to 16-bit PCM and
payload bits go into the low byte of each sample. Output must be lossless
(WAV or FLAC); MP3/AAC/Opus would destroy the hidden bits.

Higher-resolution sources (24-bit, float) are converted to 16-bit.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

LOSSLESS_EXTS = {".wav", ".flac"}


def read_samples(path: str) -> tuple[np.ndarray, int, int]:
    """Decode the first audio stream to (int16 samples, rate, channels).
    Samples are interleaved by channel."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0",
         "-print_format", "json", "-show_streams", path],
        capture_output=True, text=True, check=True,
    )
    streams = json.loads(out.stdout)["streams"]
    if not streams:
        raise ValueError(f"No audio stream found in {path}.")
    rate, channels = int(streams[0]["sample_rate"]), int(streams[0]["channels"])
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0",
         "-f", "s16le", "-acodec", "pcm_s16le", "-"],
        capture_output=True, check=True,
    )
    samples = np.frombuffer(proc.stdout, dtype="<i2").copy()
    if samples.size == 0:
        raise ValueError(f"Decoded 0 audio samples from {path}.")
    return samples, rate, channels


def low_bytes(samples: np.ndarray) -> np.ndarray:
    """Writable uint8 view of each little-endian sample's low byte."""
    return samples.view(np.uint8)[0::2]


def write_lossless(path: str, samples: np.ndarray, rate: int, channels: int) -> None:
    ext = Path(path).suffix.lower()
    if ext not in LOSSLESS_EXTS:
        raise ValueError(f"Audio output must be one of {sorted(LOSSLESS_EXTS)}, not '{ext}'.")
    codec = "pcm_s16le" if ext == ".wav" else "flac"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "s16le", "-ar", str(rate), "-ac", str(channels), "-i", "-",
         "-c:a", codec, path],
        input=samples.tobytes(), check=True,
    )
