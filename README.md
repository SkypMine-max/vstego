# vstego

An OutGuess-style steganography tool extended to cover **all four**
combinations of image/video carriers and secrets:

| Carrier \ Secret | Image            | Video            |
|------------------|-------------------|-------------------|
| **Image**        | image in image     | video in image     |
| **Video**        | image in video      | video in video      |

The secret isn't limited to images/video — vstego hides the raw bytes
of whatever file you point it at, so a secret can just as easily be a
`.txt`, `.pdf`, `.docx`, `.zip`, or any other file type. The table
above covers the two combinations this project specifically adds
auto-fitting logic for (video secrets are big, so they may need
shrinking to fit a carrier). Any other file type is embedded as-is,
since it's almost always far smaller than a video.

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
preserved untouched either way.

## Install

```bash
cd vstego
pip install -e .
# requires ffmpeg + ffprobe on PATH, plus numpy and Pillow (installed automatically)
```

## CLI usage

```bash
# image in image
vstego hide -k MyPassphrase -c cover.png -s secret.png -o stego.png
vstego reveal -k MyPassphrase -c stego.png -o recovered_secret.png

# image in video
vstego hide -k MyPassphrase -c cover.mkv -s secret.png -o stego.mkv

# video in video
vstego hide -k MyPassphrase -c cover.mkv -s secret.mp4 -o stego.mkv

# video in image (auto-shrinks the secret video to fit; --report shows by how much)
vstego hide -k MyPassphrase -c cover.png -s secret.mp4 -o stego.png --report

# reveal works the same way regardless of what kind of secret was hidden
vstego reveal -k MyPassphrase -c stego.mkv -o recovered.bin
```

Notes:

* The **carrier** on input can be any ffmpeg/Pillow-readable format
  (mp4, jpg, etc.); the **output** of `hide` must be lossless
  (`.png`/`.bmp`/`.tif` or `.mkv`), since that's what stays intact.
* Without `-k`, an empty key is used (anyone can read it back).
* vstego doesn't store the secret's original filename/extension —
  only its bytes. If you forget what you hid, recover with a neutral
  extension and identify it with `file recovered.bin` (macOS/Linux).

## Library usage

```python
import vstego

vstego.embed_in_image("cover.png", "secret.png", "stego.png", key="hunter2")
data = vstego.extract_from_image("stego.png", key="hunter2")

vstego.embed_in_video("cover.mkv", "secret.mp4", "stego.mkv", key="hunter2")
data = vstego.extract_from_video("stego.mkv", key="hunter2")

info = vstego.embed_video_in_image("cover.png", "secret.mp4", "stego.png", key="hunter2")
print(info)  # {'resized': True/False, 'secret_bytes_embedded': ..., 'capacity_bytes': ...}
```

## How capacity works (quick math)

For `bit_depth=1`, capacity in bytes = `width * height * 3` (RGB) for
an image, or `sum over all frames of width * height * 3` for a video.
A 1920x1080 video at 30fps for 10s has ~1,920×1080×3×300 ≈ **1.85 GB**
of capacity — plenty for another full video. A single 1920x1080 photo
has ~6.2 MB of capacity — plenty for another photo, tight for more
than a few seconds of video (hence the auto-shrink for video-in-image).

## Limitations / honesty about detectability

Unlike OutGuess's JPEG mode (which preserves DCT-coefficient frequency
statistics so no known statistical test flags it), this LSB-based
approach is **not** statistically invisible — LSB-plane steganography
is detectable by standard tools (chi-square attacks, sample-pair
analysis, etc.), especially at `--bit-depth` > 1 or when a large
fraction of the carrier's capacity is used. It's intended as a
generalization of OutGuess's *mechanism* (seeded bit selection,
checked header, capacity-aware embedding) to video, not as a claim of
JPEG-OutGuess-grade undetectability for arbitrary pixel data.

## Credit

Inspired by [OutGuess](https://github.com/resurrecting-open-source-projects/outguess),
a JPEG/PNM/PPM steganographic tool. vstego is **not** a fork or a
derivative of OutGuess's codebase — it's an independent Python
implementation that reuses OutGuess's core *ideas* (a passphrase-seeded
walk over redundant bits, an embedded length+checksum header, and
capacity checking before writing) and extends them to cover video
carriers and secrets, which OutGuess itself does not support.

Built with assistance from Claude (Anthropic).

## Signature 

- RSA key 20D11F7BF1281F4A14FC5AE72A0A42667FDF5FAC
- The ZIP was signed without signature.asc being included. Make sure signature.asc is removed from the ZIP before verifying the signature.
