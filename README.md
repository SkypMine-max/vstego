# vstego

An OutGuess-style steganography tool extended to cover **all four**
combinations of image/video carriers and secrets:

| Carrier \ Secret | Image            | Video            |
|------------------|-------------------|-------------------|
| **Image**        | image in image     | video in image     |
| **Video**        | image in video      | video in video      |

**The secret isn't limited to images/video** — vstego hides the raw
bytes of whatever file you point it at, so a secret can just as easily
be a `.txt`, `.pdf`, `.docx`, `.zip`, or any other file type. The table
above covers the two combinations this project specifically adds
auto-fitting logic for (video secrets are big, so they may need
shrinking to fit a carrier — see "Automatic fitting" below); any other
file type is embedded as-is with no special handling needed, since it's
almost always far smaller than a video.

## What it keeps from OutGuess

* **Seeded pseudo-random bit walk.** A passphrase (`-k`) seeds a
  deterministic permutation over the carrier's redundant bits (the
  low bit(s) of each colour byte), so the hidden data is scattered
  across the whole carrier instead of written sequentially — not
  detectable just by looking at the first few rows/frames. The same
  key reproduces the same walk for extraction, nothing extra is
  stored.
* **Embedded, checked header.** Every payload is prefixed with a
  magic value, a length, and a CRC32 (optionally zlib-compressed
  first), so extraction knows exactly how many bits to read and can
  tell you plainly if the key was wrong or the carrier was damaged —
  the same idea as OutGuess's own embedded length field.
* **Capacity checking before writing anything.** If the secret does
  not fit, you get a clear error with the numbers (bits needed vs.
  bits available) instead of silent corruption, mirroring OutGuess's
  own "usable bits" reporting.
* **Tunable stealth/capacity trade-off.** `--bit-depth` controls how
  many low bits per channel byte are used (1 = classic, stealthiest
  LSB; higher = more capacity, more visible/statistically detectable
  noise) — a generalisation of OutGuess's own embedding-rate tuning.

## What's new for video

* **Lossless-only carrier output**, enforced by the tool itself:
  images must be saved as PNG/BMP/TIFF, video as FFV1 inside MKV.
  Anything lossy (JPEG, H.264, standard MP4/WebM, etc.) would destroy
  the hidden bits the moment it's written, so vstego refuses those
  extensions for *output* rather than silently producing a broken
  file. (A lossy format is perfectly fine as the *secret* you're
  hiding — see below.)
* **Secrets are hidden as their own file bytes**, not decoded to raw
  pixels first. A secret image or video is usually already
  compressed (PNG/MP4/etc.), so its file is far smaller than its raw
  pixel data — this is what makes "video in video" and even "video in
  image" practical at all.
* **Automatic fitting for video-in-image.** A still image has far
  less redundant-bit capacity than a video, so if the secret video's
  file doesn't fit, vstego automatically re-encodes it at shrinking
  resolution/quality/frame-rate until it does (and tells you so),
  instead of just failing. You can always use a less cramped carrier
  image for a higher-quality result.
* **Original audio is preserved** when hiding something inside a
  video carrier (the audio track isn't touched or used for capacity —
  only the picture is).
* **Any file type can be a secret.** The only thing vstego embeds is
  the secret file's raw bytes plus a small header (magic/length/CRC32)
  — it never looks at or depends on the file's content or extension.
  That means `.txt`, `.pdf`, `.docx`, `.zip`, or anything else works
  exactly like hiding an image or video does:

  ```bash
  vstego hide -c cover.png -s notes.txt -o stego.png
  vstego hide -c cover.mkv -s contract.pdf -o stego.mkv
  ```

  The only thing that changes between file types is **size** —
  text files are tiny and essentially never hit a capacity limit;
  PDFs and other documents vary; images and video are the only
  types big enough to realistically need the auto-fit/bit-depth
  options described elsewhere in this README.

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

* The **carrier** passed to `hide`/`reveal` can be *any* ffmpeg-readable
  video, or any Pillow-readable image, for *input* — but the **output**
  (`-o` on `hide`) must be `.png`/`.bmp`/`.tif` for an image carrier or
  `.mkv` for a video carrier, since that's what stays lossless.
* The **secret** can be literally any file — commonly an image or
  video, in whatever format it's already in (PNG, JPG, MP4, etc.) —
  its exact bytes are what get hidden and recovered.
* Without `-k`, an empty key is used (anyone can read it back) — just
  like running OutGuess without `-k`.
* **vstego does not store the secret's original filename or
  extension** — only its raw bytes. That means `reveal` has no way to
  know whether what it recovered was a `.txt`, `.pdf`, `.png`, etc.;
  it just writes the bytes to whatever path you give `-o`. In
  practice this is rarely an issue since you already know what you
  hid, but if you ever forget (or are handing a stego file to someone
  who wasn't told), recover it with a neutral extension first and
  identify it afterward:

  ```bash
  vstego reveal -c stego.mkv -o recovered.bin
  file recovered.bin          # macOS/Linux: inspects the actual bytes
                               # and reports the real file type, e.g.
                               # "PDF document, version 1.7"
  mv recovered.bin recovered.pdf
  ```

  (On Windows without WSL/Git Bash, there's no built-in `file`
  command; `Get-Content recovered.bin -Encoding Byte -TotalCount 8 |
  Format-Hex` and comparing the first bytes against known file
  signatures works as a manual substitute.)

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

## Layout

```
vstego/
  core.py       bit-level primitives: seeded PRNG walk, header pack/unpack, capacity math
  imageio_.py   lossless still-image load/save
  videoio.py    ffmpeg-pipe based lossless video decode/encode + audio remuxing
  api.py        the four embed_*/extract_* functions + video-in-image auto-fit
  cli.py        outguess-style `hide` / `reveal` command-line tool
```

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
