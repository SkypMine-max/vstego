"""
vstego.videoio
~~~~~~~~~~~~~~
Video carrier I/O via ffmpeg subprocess pipes.

The single most important rule in this whole project: a video carrier
that has had payload bits written into pixel LSBs MUST be stored with a
*mathematically lossless* codec, in a *lossless pixel format* (full
4:4:4 chroma, no subsampling), or every hidden bit is destroyed the
moment the file is written. We use FFV1 video in an MKV container with
pix_fmt rgb24, which satisfies both constraints and is natively
supported by ffmpeg.

Ordinary "lossless-looking" choices that do NOT actually work, and why
we avoid them:
  * H.264 "-qp 0"      -> still converts to YUV 4:2:0 by default, which
                           destroys per-pixel RGB LSBs on chroma planes
                           and even luma can shift at block boundaries.
  * Re-saving as .mp4/.mov/.webm -> all of their common codecs are lossy.
  * JPEG frames          -> lossy by construction.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass

import numpy as np

if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
    raise RuntimeError("ffmpeg/ffprobe not found on PATH -- required for video stego.")


@dataclass
class VideoInfo:
    width: int
    height: int
    fps: float
    n_frames: int
    has_audio: bool


def has_video_stream(path: str) -> bool:
    """True if `path` has real moving video (embedded cover art doesn't count)."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", path],
        capture_output=True, text=True, check=True,
    )
    return any(
        s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")
        for s in json.loads(out.stdout)["streams"]
    )


def probe(path: str) -> VideoInfo:
    out = subprocess.run(
        [
            "ffprobe", "-v", "error", "-print_format", "json",
            "-show_streams", path,
        ],
        capture_output=True, text=True, check=True,
    )
    info = json.loads(out.stdout)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    has_audio = any(s["codec_type"] == "audio" for s in info["streams"])
    num, den = (v.get("avg_frame_rate") or v.get("r_frame_rate") or "25/1").split("/")
    fps = float(num) / float(den) if float(den) else float(num)
    n_frames = int(v.get("nb_frames", 0) or 0)
    if n_frames == 0:
        # Container didn't report a frame count (common for some formats);
        # fall back to duration * fps.
        dur = float(v.get("duration", 0) or 0)
        n_frames = max(1, round(dur * fps)) if dur else 0
    return VideoInfo(width=int(v["width"]), height=int(v["height"]), fps=fps,
                      n_frames=n_frames, has_audio=has_audio)


def read_all_frames_rgb(path: str) -> tuple[np.ndarray, VideoInfo]:
    """Decode every frame of `path` to an (T, H, W, 3) uint8 RGB array."""
    info = probe(path)
    cmd = [
        "ffmpeg", "-v", "error", "-i", path,
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=True)
    raw = np.frombuffer(proc.stdout, dtype=np.uint8)
    frame_size = info.width * info.height * 3
    n = raw.size // frame_size
    if n == 0:
        raise ValueError(f"Decoded 0 frames from {path}; is it a valid video?")
    frames = raw[: n * frame_size].reshape(n, info.height, info.width, 3)
    info.n_frames = n
    return frames.copy(), info  # copy: make writable + own the memory


def write_frames_lossless_mkv(path: str, frames: np.ndarray, fps: float) -> None:
    """Encode an (T, H, W, 3) uint8 RGB array to lossless FFV1/MKV."""
    if not path.lower().endswith(".mkv"):
        raise ValueError("Lossless video carrier output must use the .mkv extension (FFV1).")
    n, h, w, _ = frames.shape
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
        "-i", "-",
        "-c:v", "ffv1", "-level", "3", "-pix_fmt", "rgb24",
        path,
    ]
    subprocess.run(cmd, input=frames.tobytes(), check=True)


def mux_original_audio(video_only_path: str, original_with_audio: str, final_path: str) -> bool:
    """
    Best-effort: copy the original audio track (untouched, no need to
    hide anything in it) onto the stego video. Returns True if an audio
    track was found and copied, False if the source had no audio
    (final_path will just be a copy of video_only_path in that case).
    """
    info = probe(original_with_audio)
    if not info.has_audio:
        shutil.copyfile(video_only_path, final_path)
        return False
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", video_only_path, "-i", original_with_audio,
        "-map", "0:v:0", "-map", "1:a:0?",
        "-c:v", "copy", "-c:a", "copy",
        final_path,
    ]
    subprocess.run(cmd, check=True)
    return True
