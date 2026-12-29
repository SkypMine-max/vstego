"""
vstego.api
~~~~~~~~~~
The four user-facing operations:

    image -> image     embed_image_in_image   / extract_from_image
    image -> video      embed_in_video         / extract_from_video
    video -> video       embed_in_video         / extract_from_video
    video -> image        embed_video_in_image / extract_from_image

Secrets are always embedded as the raw bytes of a *file* (whatever file
format the secret already is, e.g. secret.png or secret.mp4). This is
simpler and more capacity-efficient than re-decoding to raw pixels: a
compressed image/video file is already far smaller than its raw pixel
data, so more of it fits in the carrier's redundant bits.

The carrier is always walked as one flat stream of pixel bytes (for a
video: every frame concatenated), using the seeded PRNG walk from
vstego.core, so the payload is scattered across the *entire* carrier
rather than crammed into its first few frames or rows.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from . import audioio as aio
from . import core
from . import imageio_ as iio
from . import videoio as vio


# ---------------------------------------------------------------- utils --

def _read_file_bytes(path: str) -> bytes:
    return Path(path).read_bytes()


def _write_file_bytes(path: str, data: bytes) -> None:
    Path(path).write_bytes(data)


def required_bits(secret_path: str) -> int:
    payload = core.pack_payload(_read_file_bytes(secret_path))
    return len(payload) * 8


def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


# -------------------------------------------------- image <- * carriers --

def embed_in_image(carrier_image: str, secret_path: str, output_image: str,
                    key: str | bytes | None = None, bit_depth: int = 1) -> None:
    """Hide the bytes of `secret_path` (image OR video file) inside
    `carrier_image`, writing a lossless PNG/BMP/TIFF to `output_image`."""
    arr = iio.load_image_rgb(carrier_image)
    flat = iio.flat_view(arr)
    payload = _read_file_bytes(secret_path)
    core.embed_bytes_in_flat_carrier(flat, payload, key, bit_depth)
    iio.save_image_lossless(output_image, arr)


def extract_from_image(stego_image: str, key: str | bytes | None = None,
                        bit_depth: int = 1) -> bytes:
    arr = iio.load_image_rgb(stego_image)
    flat = iio.flat_view(arr)
    return core.extract_bytes_from_flat_carrier(flat, key, bit_depth)


# -------------------------------------------------- video <- * carriers --

def embed_in_video(carrier_video: str, secret_path: str, output_video: str,
                    key: str | bytes | None = None, bit_depth: int = 1,
                    keep_audio: bool = True) -> None:
    """Hide the bytes of `secret_path` (image OR video file) inside every
    frame of `carrier_video`, writing a lossless FFV1/MKV to `output_video`
    (must end in .mkv)."""
    frames, info = vio.read_all_frames_rgb(carrier_video)
    flat = frames.reshape(-1)
    payload = _read_file_bytes(secret_path)
    core.embed_bytes_in_flat_carrier(flat, payload, key, bit_depth)
    frames = flat.reshape(info.n_frames, info.height, info.width, 3)

    if keep_audio and info.has_audio:
        with tempfile.TemporaryDirectory() as tmp:
            silent = os.path.join(tmp, "video_only.mkv")
            vio.write_frames_lossless_mkv(silent, frames, info.fps)
            vio.mux_original_audio(silent, carrier_video, output_video)
    else:
        vio.write_frames_lossless_mkv(output_video, frames, info.fps)


def extract_from_video(stego_video: str, key: str | bytes | None = None,
                        bit_depth: int = 1) -> bytes:
    frames, _info = vio.read_all_frames_rgb(stego_video)
    flat = frames.reshape(-1)
    return core.extract_bytes_from_flat_carrier(flat, key, bit_depth)


# ------------------------------------------- fitting a big secret video --

def fit_video_to_capacity(secret_video: str, capacity_bytes: int, workdir: str) -> str:
    """
    If `secret_video`'s file size (after our header overhead) already
    fits `capacity_bytes`, return it unchanged. Otherwise re-encode it
    with shrinking resolution/quality (mirroring OutGuess's own
    "does it fit, try harder if not" philosophy) until it does, or
    raise core.CapacityError if even the smallest attempt doesn't fit.

    Note: this makes the secret video lossy. That trade-off is
    inherent -- a full-resolution raw video almost never fits inside
    the LSBs of a single still image -- so we shrink deliberately
    instead of failing outright, and we tell the caller what we did.
    """
    overhead = core.HEADER_STRUCT.size
    budget = capacity_bytes - overhead
    if budget <= 0:
        raise core.CapacityError("Carrier has essentially no usable capacity.")

    size = os.path.getsize(secret_video)
    if size <= budget:
        return secret_video

    # Audio-only .mp4/.webm can't be shrunk as video. Embed as-is and let
    # the capacity check (which runs after compression) decide.
    if not vio.has_video_stream(secret_video):
        return secret_video

    info = vio.probe(secret_video)
    # libx264 (not libx265: it segfaults on very small frame sizes) at
    # shrinking resolution/quality/framerate, each attempt more aggressive.
    attempts = [
        # (scale factor, crf, fps_cap)
        (1.0, 28, info.fps), (0.75, 30, info.fps), (0.5, 32, min(info.fps, 24)),
        (0.35, 34, min(info.fps, 20)), (0.25, 36, min(info.fps, 15)),
        (0.15, 40, 10), (0.1, 44, 8),
    ]
    for i, (scale, crf, fps) in enumerate(attempts):
        out = os.path.join(workdir, f"fit_attempt_{i}.mp4")
        w = max(64, int(info.width * scale) // 2 * 2)
        h = max(64, int(info.height * scale) // 2 * 2)
        cmd = [
            "ffmpeg", "-y", "-v", "error", "-i", secret_video,
            "-vf", f"scale={w}:{h}", "-r", str(fps),
            "-c:v", "libx264", "-crf", str(crf), "-an",
            out,
        ]
        try:
            subprocess.run(cmd, check=True)
        except subprocess.CalledProcessError:
            continue  # this attempt failed to encode; try the next, more aggressive one
        if os.path.exists(out) and os.path.getsize(out) <= budget:
            return out
    raise core.CapacityError(
        f"Even heavily compressed, the secret video does not fit this carrier's "
        f"{human_bytes(budget)} of usable capacity. Use a larger/longer carrier "
        f"video, or a shorter/lower-resolution secret video."
    )


def embed_video_in_image(carrier_image: str, secret_video: str, output_image: str,
                          key: str | bytes | None = None, bit_depth: int = 1) -> dict:
    """
    Convenience wrapper: a still image's capacity is tiny compared to a
    video, so this auto-shrinks `secret_video` (see fit_video_to_capacity)
    before embedding, and reports what it did.
    """
    arr = iio.load_image_rgb(carrier_image)
    cap_bits = core.capacity_bits(arr.size, bit_depth)
    cap_bytes = cap_bits // 8
    with tempfile.TemporaryDirectory() as tmp:
        fitted = fit_video_to_capacity(secret_video, cap_bytes, tmp)
        used_path = os.path.join(tmp, "fitted_copy.mp4") if fitted != secret_video else secret_video
        if fitted != secret_video:
            fitted_path = fitted
        else:
            fitted_path = secret_video
        payload = _read_file_bytes(fitted_path)
        flat = iio.flat_view(arr)
        core.embed_bytes_in_flat_carrier(flat, payload, key, bit_depth)
        iio.save_image_lossless(output_image, arr)
        return {
            "resized": fitted_path != secret_video,
            "secret_bytes_embedded": len(payload),
            "capacity_bytes": cap_bytes,
        }


# -------------------------------------------------- audio <- * carriers --

def embed_in_audio(carrier_audio: str, secret_path: str, output_audio: str,
                    key: str | bytes | None = None, bit_depth: int = 1) -> None:
    """Hide the bytes of `secret_path` inside `carrier_audio`, writing a
    lossless WAV/FLAC to `output_audio`."""
    samples, rate, channels = aio.read_samples(carrier_audio)
    payload = _read_file_bytes(secret_path)
    core.embed_bytes_in_flat_carrier(aio.low_bytes(samples), payload, key, bit_depth)
    aio.write_lossless(output_audio, samples, rate, channels)


def extract_from_audio(stego_audio: str, key: str | bytes | None = None,
                        bit_depth: int = 1) -> bytes:
    samples, _rate, _channels = aio.read_samples(stego_audio)
    return core.extract_bytes_from_flat_carrier(aio.low_bytes(samples), key, bit_depth)


def embed_video_in_audio(carrier_audio: str, secret_video: str, output_audio: str,
                          key: str | bytes | None = None, bit_depth: int = 1) -> dict:
    """Like embed_video_in_image: shrink the secret video if needed, then hide it."""
    samples, rate, channels = aio.read_samples(carrier_audio)
    flat = aio.low_bytes(samples)
    cap_bytes = core.capacity_bits(flat.size, bit_depth) // 8
    with tempfile.TemporaryDirectory() as tmp:
        fitted = fit_video_to_capacity(secret_video, cap_bytes, tmp)
        payload = _read_file_bytes(fitted)
        core.embed_bytes_in_flat_carrier(flat, payload, key, bit_depth)
        aio.write_lossless(output_audio, samples, rate, channels)
        return {
            "resized": fitted != secret_video,
            "secret_bytes_embedded": len(payload),
            "capacity_bytes": cap_bytes,
        }
