"""
vstego.imageio_
~~~~~~~~~~~~~~~
Still-image carrier I/O. Named imageio_ to avoid shadowing the imageio
package if it's ever installed alongside this.

Images MUST be saved losslessly (PNG/BMP/TIFF) after embedding -- JPEG's
quantisation would destroy the LSBs we just wrote. We enforce that on
the way out.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

LOSSLESS_EXTS = {".png", ".bmp", ".tif", ".tiff"}


def load_image_rgb(path: str) -> np.ndarray:
    img = Image.open(path).convert("RGB")
    return np.array(img, dtype=np.uint8)  # H x W x 3


def save_image_lossless(path: str, arr: np.ndarray) -> None:
    ext = Path(path).suffix.lower()
    if ext not in LOSSLESS_EXTS:
        raise ValueError(
            f"Refusing to save stego output as '{ext}': that format is lossy or "
            f"re-encodes pixels and would destroy the hidden data. "
            f"Use one of: {sorted(LOSSLESS_EXTS)} (PNG recommended)."
        )
    Image.fromarray(arr, mode="RGB").save(path)


def flat_view(arr: np.ndarray) -> np.ndarray:
    """A flat uint8 view sharing memory with arr (writes propagate back)."""
    return arr.reshape(-1)
