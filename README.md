# vstego

An OutGuess-style steganography tool that hides files inside images,
video and audio.

| Carrier \ Secret | Image | Video | Audio | Output format |
|------------------|-------|-------|-------|---------------|
| **Image**        | yes   | yes (auto-shrinks) | yes | `.png` `.bmp` `.tif` `.tiff` |
| **Video**        | yes   | yes   | yes   | `.mkv` |
| **Audio**        | yes   | yes (auto-shrinks) | yes | `.wav` `.flac` |

The secret isn't limited to media. vstego hides the raw bytes of whatever
file you point it at (`.txt`, `.pdf`, `.docx`, `.zip`, ...), compressing
them first when that makes them smaller. The only thing it shrinks
automatically is a video secret that's too big for an image or audio
carrier. Anything else that doesn't fit is reported as a capacity error.

## When a video gets shrunk

**If the carrier is big enough, you're fine:** the video is stored exactly
as it is, sound included, and comes back identical. For example, a 3.3 MB
video fits at bit depth 1 in about 5.5 minutes of stereo audio or a
10-megapixel image. Shrinking only happens when it doesn't fit.

If a video secret is too big for an image or audio carrier, vstego
re-encodes a copy of it as `.mp4` at progressively lower quality,
resolution and frame rate until it fits. **The shrunk copy has no
sound.** Your original file isn't changed. If even the smallest version
doesn't fit, you get a capacity error and nothing is written.

To keep the original video and its sound, use a carrier big enough to
hold the whole file, a higher `--bit-depth`, or a video carrier (which
never shrinks the secret). `--report` prints `resized to fit: False`
when the video was stored unchanged.

## Audio carriers

The input can be MP3, M4A, AAC, OGG, Opus, AIFF, FLAC or WAV (audio-only
`.mp4`/`.webm` work too), but the output must be `.wav` or `.flac`.
Audio is processed as 16-bit, so higher-resolution sources are reduced.
FLAC files are usually smaller than WAV; both keep the hidden data.

Don't convert the output to MP3 or send it through anything that
re-compresses audio. That destroys the hidden data.

## Why .mkv, not .mp4

Hidden data lives in tiny, otherwise-invisible changes to pixel
values. `.mp4`'s usual codecs (H.264/HEVC) always recompress the
picture — they deliberately discard "unimportant" detail to shrink
file size, and that's exactly where the hidden bits live. Saving as
`.mp4` would silently destroy everything hidden, even though the
video would still look normal.

`.mkv` here means **FFV1**, a codec that's mathematically lossless:
every pixel comes out exactly as written, hidden bits included. It's
the only output format this tool can guarantee survives intact, so
`hide`'s `-o` must be `.mkv` for a video carrier (or `.png`/`.bmp`/`.tif`
for an image carrier). The trade-off: `.mkv`/FFV1 files are much
bigger than compressed video. The carrier's original audio track is
preserved untouched (nothing is hidden in it) unless you pass
`--no-audio`.

## Install

Needs Python 3.10+ and `ffmpeg`/`ffprobe` on your PATH
(macOS: `brew install ffmpeg`). numpy and Pillow are installed for you.

```bash
cd vstego-main
python3 -m pip install -e .
```

`-e` runs the code from this folder. If you move, rename or replace the
folder, run the install command again, or you'll get
`ModuleNotFoundError: No module named 'vstego'`.

## CLI usage

```bash
# image in image
vstego hide -k MyPassphrase -c cover.png -s secret.png -o stego.png
vstego reveal -k MyPassphrase -c stego.png -o recovered_secret.png

# image in video
vstego hide -k MyPassphrase -c cover.mkv -s secret.png -o stego.mkv

# video in video
vstego hide -k MyPassphrase -c cover.mkv -s secret.mp4 -o stego.mkv

# video in image (auto-shrinks the secret video to fit; --report shows whether it was shrunk)
vstego hide -k MyPassphrase -c cover.png -s secret.mp4 -o stego.png --report

# image, video or any file in audio
vstego hide -k MyPassphrase -c song.mp3 -s secret.png -o stego.flac
vstego reveal -k MyPassphrase -c stego.flac -o recovered_secret.png

# reveal works the same way regardless of what kind of secret was hidden
vstego reveal -k MyPassphrase -c stego.mkv -o recovered.bin
```

Options:

* `-k` passphrase. Without it, anyone with vstego can read the secret.
* `--bit-depth 1-8` low bits used per pixel channel or audio sample
  (default 1). Higher holds more but is easier to see, hear and detect.
  Use the same value for `hide` and `reveal`.
* `--report` shows whether a video secret was shrunk to fit an image or
  audio carrier.
* `--no-audio` drops the soundtrack of a video carrier.

Notes:

* The carrier you read on `hide` can be lossy (JPEG, MP4, MP3); the
  output must be lossless.
* The secret's filename and extension aren't stored. If you forget what
  you hid, reveal to `recovered.bin`, run `file recovered.bin`
  (macOS/Linux) and rename it to match.
* On macOS, screenshot names contain a special space before "AM"/"PM".
  Drag the file into Terminal instead of typing its name.
* Files hidden with `--bit-depth` above 1 by earlier versions were
  corrupted when written. Hide them again from the originals.

## Library usage

```python
import vstego

vstego.embed_in_image("cover.png", "secret.png", "stego.png", key="hunter2")
data = vstego.extract_from_image("stego.png", key="hunter2")

vstego.embed_in_video("cover.mkv", "secret.mp4", "stego.mkv", key="hunter2")
data = vstego.extract_from_video("stego.mkv", key="hunter2")

info = vstego.embed_video_in_image("cover.png", "secret.mp4", "stego.png", key="hunter2")
print(info)  # {'resized': True/False, 'secret_bytes_embedded': ..., 'capacity_bytes': ...}

vstego.embed_in_audio("song.mp3", "secret.png", "stego.flac", key="hunter2")
data = vstego.extract_from_audio("stego.flac", key="hunter2")
info = vstego.embed_video_in_audio("song.mp3", "secret.mp4", "stego.flac", key="hunter2")
```

## How capacity works

Each pixel channel or audio sample holds `bit_depth` bits, so in bytes:

| Carrier | Capacity | Example at bit depth 1 |
|---------|----------|------------------------|
| Image | width x height x 3 x bit_depth / 8 | 1920x1080: about 780 KB |
| Video | image capacity x number of frames | 1920x1080, 30 fps, 10 s: about 230 MB |
| Audio | sample rate x channels x seconds x bit_depth / 8 | 44.1 kHz stereo, 3 min: about 2 MB |

A small header (17 bytes) comes out of that total.

Large carriers need a lot of memory: roughly 8 bytes of RAM for every bit
of capacity, whatever the size of the secret. The 10-second 1080p video
above would need about 15 GB, so use short or low-resolution carrier
videos.

## Limitations / honesty about detectability

Unlike OutGuess's JPEG mode (which preserves DCT-coefficient frequency
statistics so no known statistical test flags it), this LSB-based
approach is **not** statistically invisible — LSB-plane steganography
(in pixels or audio samples) is detectable by standard tools (chi-square attacks, sample-pair
analysis, etc.), especially at `--bit-depth` > 1 or when a large
fraction of the carrier's capacity is used. It's intended as a
generalization of OutGuess's *mechanism* (seeded bit selection,
checked header, capacity-aware embedding) to video and audio, not as a claim of
JPEG-OutGuess-grade undetectability for arbitrary pixel data.

## Credit

Inspired by [OutGuess](https://github.com/resurrecting-open-source-projects/outguess),
a JPEG/PNM/PPM steganographic tool. vstego is **not** a fork or a
derivative of OutGuess's codebase — it's an independent Python
implementation that reuses OutGuess's core *ideas* (a passphrase-seeded
walk over redundant bits, an embedded length+checksum header, and
capacity checking before writing) and extends them to cover video
and audio carriers, which OutGuess itself does not support.

Built with assistance from Claude (Anthropic).

## Signature 

- RSA key **20D11F7BF1281F4A14FC5AE72A0A42667FDF5FAC**
- The **signature.asc** can be found as a release to verify the signature
