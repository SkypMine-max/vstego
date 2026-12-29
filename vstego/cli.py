"""
vstego CLI -- outguess-style usage, generalized to images AND video.

    Hide:
        vstego hide -k KEY -c carrier.(png|mkv|mp4) -s secret.(png|mp4) -o output.(png|mkv)

    Reveal:
        vstego reveal -k KEY -c stego.(png|mkv) -o recovered_secret.bin

The carrier's type (image vs video) is auto-detected from its extension;
the secret can be *any* file (an image or a video) -- its exact bytes are
what gets hidden and later recovered bit-for-bit.

Examples
--------
  Image in image   (classic OutGuess-style, but any image, LSB-based):
      vstego hide -k hunter2 -c cover.png -s secret.png -o stego.png

  Image in video:
      vstego hide -k hunter2 -c cover.mkv -s secret.png -o stego.mkv

  Video in video:
      vstego hide -k hunter2 -c cover.mkv -s secret.mp4 -o stego.mkv

  Video in image (secret is auto-shrunk to fit -- see --report):
      vstego hide -k hunter2 -c cover.png -s secret.mp4 -o stego.png --report

  Image or video in audio (output must be .wav or .flac):
      vstego hide -k hunter2 -c song.mp3 -s secret.png -o stego.flac

  Recover whatever was hidden (works for any of the above):
      vstego reveal -k hunter2 -c stego.mkv -o recovered.bin
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import api
from . import videoio as vio
from .core import CapacityError

# Lossless formats -- the only ones this tool will ever WRITE a stego
# carrier to (hide's -o, and therefore what reveal's -c must be).
LOSSLESS_IMAGE_EXTS = {".png", ".bmp", ".tif", ".tiff"}
LOSSLESS_VIDEO_EXTS = {".mkv"}
LOSSLESS_AUDIO_EXTS = {".wav", ".flac"}

# Any format ffmpeg/Pillow can read -- used only to classify an INPUT
# carrier on 'hide' (it can be lossy; it's just being read, not written).
READABLE_IMAGE_EXTS = LOSSLESS_IMAGE_EXTS | {".jpg", ".jpeg", ".gif", ".webp", ".heic"}
READABLE_VIDEO_EXTS = LOSSLESS_VIDEO_EXTS | {".mp4", ".mov", ".avi", ".webm", ".m4v", ".flv", ".wmv"}
READABLE_AUDIO_EXTS = LOSSLESS_AUDIO_EXTS | {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".aif", ".aiff"}


def _kind_strict(path: str) -> str:
    """Classify a path that must already be lossless -- used for 'hide's
    -o output and 'reveal's -c input, both of which are/must-be stego
    carriers this tool itself wrote."""
    ext = Path(path).suffix.lower()
    if ext in LOSSLESS_IMAGE_EXTS:
        return "image"
    if ext in LOSSLESS_VIDEO_EXTS:
        return "video"
    if ext in LOSSLESS_AUDIO_EXTS:
        return "audio"
    raise SystemExit(
        f"error: '{path}' has unsupported extension '{ext}'. "
        f"A stego carrier must be lossless: images {sorted(LOSSLESS_IMAGE_EXTS)}, "
        f"video {sorted(LOSSLESS_VIDEO_EXTS)} (FFV1), audio {sorted(LOSSLESS_AUDIO_EXTS)}.  MP4/JPEG/MP3/etc are fine as "
        f"*secrets*, or as the carrier you read FROM on 'hide' -- just not as "
        f"something this tool writes hidden data into."
    )


def _kind_readable(path: str) -> str:
    """Classify a carrier being READ on 'hide' -- any common image or
    video format is fine here; it's never re-saved in this format."""
    ext = Path(path).suffix.lower()
    if ext in READABLE_IMAGE_EXTS:
        return "image"
    if ext in READABLE_VIDEO_EXTS:
        # audio-only .mp4/.webm count as audio
        if Path(path).is_file() and not vio.has_video_stream(path):
            return "audio"
        return "video"
    if ext in READABLE_AUDIO_EXTS:
        return "audio"
    raise SystemExit(
        f"error: '{path}' has unrecognized extension '{ext}' -- expected a "
        f"common image format ({sorted(READABLE_IMAGE_EXTS)}), video format "
        f"({sorted(READABLE_VIDEO_EXTS)}) or audio format ({sorted(READABLE_AUDIO_EXTS)})."
    )


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="vstego", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    hide = sub.add_parser("hide", help="hide a secret file inside a carrier image/video/audio")
    hide.add_argument("-c", "--carrier", required=True, help="cover image/video/audio")
    hide.add_argument("-s", "--secret", required=True, help="file to hide (image or video)")
    hide.add_argument("-o", "--output", required=True, help="stego output (lossless)")
    hide.add_argument("-k", "--key", default=None, help="passphrase (default: none)")
    hide.add_argument("--bit-depth", type=int, default=1,
                       help="low bits per channel byte to use (1=stealthiest, up to 8)")
    hide.add_argument("--no-audio", action="store_true",
                       help="drop the carrier's original audio track instead of keeping it")
    hide.add_argument("--report", action="store_true",
                       help="print capacity / resize details after embedding")

    rev = sub.add_parser("reveal", help="recover a secret previously hidden with 'hide'")
    rev.add_argument("-c", "--carrier", required=True, help="stego image/video/audio")
    rev.add_argument("-o", "--output", required=True, help="where to write the recovered file")
    rev.add_argument("-k", "--key", default=None, help="passphrase used when hiding")
    rev.add_argument("--bit-depth", type=int, default=1)

    args = p.parse_args(argv)

    try:
        if args.cmd == "hide":
            carrier_kind = _kind_readable(args.carrier)   # input: any common format
            out_kind = _kind_strict(args.output)           # output: must be lossless
            if carrier_kind != out_kind:
                raise SystemExit(
                    f"error: carrier '{args.carrier}' looks like {carrier_kind}, but output "
                    f"'{args.output}' is set up for {out_kind}. Use a matching output "
                    f"extension (image carrier -> .png/.bmp/.tif, video carrier -> .mkv, audio carrier -> .wav/.flac)."
                )
            if carrier_kind in ("image", "audio"):
                secret_ext = Path(args.secret).suffix.lower()
                if secret_ext in READABLE_VIDEO_EXTS:
                    embed_video = (api.embed_video_in_image if carrier_kind == "image"
                                   else api.embed_video_in_audio)
                    info = embed_video(args.carrier, args.secret, args.output,
                                                      key=args.key, bit_depth=args.bit_depth)
                    if args.report:
                        print(f"[vstego] secret video resized to fit: {info['resized']}")
                        print(f"[vstego] embedded {api.human_bytes(info['secret_bytes_embedded'])} "
                              f"of {api.human_bytes(info['capacity_bytes'])} capacity")
                else:
                    embed = api.embed_in_image if carrier_kind == "image" else api.embed_in_audio
                    embed(args.carrier, args.secret, args.output,
                                        key=args.key, bit_depth=args.bit_depth)
            else:
                api.embed_in_video(args.carrier, args.secret, args.output, key=args.key,
                                    bit_depth=args.bit_depth, keep_audio=not args.no_audio)
            print(f"[vstego] wrote {args.output}")

        elif args.cmd == "reveal":
            kind = _kind_strict(args.carrier)
            extract = {"image": api.extract_from_image, "video": api.extract_from_video,
                       "audio": api.extract_from_audio}[kind]
            data = extract(
                args.carrier, key=args.key, bit_depth=args.bit_depth
            )
            Path(args.output).write_bytes(data)
            print(f"[vstego] recovered {api.human_bytes(len(data))} -> {args.output}")

    except CapacityError as e:
        print(f"[vstego] CAPACITY ERROR: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001
        print(f"[vstego] error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
