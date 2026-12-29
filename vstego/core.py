"""
vstego.core
~~~~~~~~~~~

Low-level bit-level steganography primitives shared by every mode
(image-in-image, image-in-video, video-in-image, video-in-video).

Design borrows the three ideas that make OutGuess OutGuess, generalised
from "redundant bits of a JPEG" to "redundant bits of any pixel buffer":

1.  A **seeded pseudo-random walk** over the carrier's redundant bits
    (here: the LSB of each colour channel of each pixel), so that the
    payload is scattered rather than written sequentially. The seed is
    derived from a user key, exactly like OutGuess's ``-k`` option.

2.  A small **fixed-format header** (magic, flags, length, CRC32)
    embedded at the very start of the walk, so extraction does not need
    to know the payload size in advance -- mirroring OutGuess's embedded
    length field.

3.  **Capacity checking before embedding.** OutGuess refuses to write a
    message that does not fit and reports the usable-bit count; we do
    the same instead of silently corrupting data.

Everything here operates on a flat ``numpy.uint8`` array view of pixel
data (the "bitplane"). Image/video-specific code (vstego.imageio /
vstego.videoio) is responsible for turning a picture or a stack of
frames into such a flat array and back.
"""
from __future__ import annotations

import struct
import zlib
import hashlib
from dataclasses import dataclass

import numpy as np

MAGIC = b"VSG1"
HEADER_STRUCT = struct.Struct(">4sBQI")  # magic, flags, payload_len, crc32
HEADER_BITS = HEADER_STRUCT.size * 8

FLAG_COMPRESSED = 0x01

# How many low bits of each byte we are willing to use. 1 = classic LSB
# (least detectable, lowest capacity). Exposed so callers can trade
# capacity for stealth, like OutGuess's bit-selection tuning.
DEFAULT_BIT_DEPTH = 1


class CapacityError(ValueError):
    """Raised when the carrier does not have enough redundant bits."""


def capacity_bits(num_bytes_in_carrier: int, bit_depth: int = DEFAULT_BIT_DEPTH) -> int:
    """Usable bit capacity of a carrier with this many addressable bytes."""
    return num_bytes_in_carrier * bit_depth


def _prng_permutation(seed: bytes, n: int) -> np.ndarray:
    """
    Deterministic pseudo-random permutation of range(n), derived from
    `seed`. Used to decide *which* of the carrier's redundant bit slots
    get used, in what order -- this is the generalised analogue of
    OutGuess's seeded iterator object.

    Uses numpy's PCG64 bit generator seeded from a SHA-256 digest of the
    key, so the same key always reproduces the same walk (required for
    extraction) without ever needing to store the permutation itself.
    """
    digest = hashlib.sha256(seed).digest()
    seed_ints = np.frombuffer(digest, dtype=np.uint32)
    rng = np.random.Generator(np.random.PCG64(seed_ints.tolist()))
    return rng.permutation(n)


def key_to_seed(key: str | bytes | None) -> bytes:
    if key is None:
        key = b""
    if isinstance(key, str):
        key = key.encode("utf-8")
    return key


def pack_payload(data: bytes, compress: bool = True) -> bytes:
    """Prefix `data` with the VSG1 header (magic/flags/len/crc32)."""
    flags = 0
    if compress:
        compressed = zlib.compress(data, 9)
        if len(compressed) < len(data):
            data, flags = compressed, flags | FLAG_COMPRESSED
    crc = zlib.crc32(data) & 0xFFFFFFFF
    header = HEADER_STRUCT.pack(MAGIC, flags, len(data), crc)
    return header + data


def unpack_payload(blob: bytes) -> bytes:
    """Inverse of pack_payload; validates magic + CRC32."""
    if len(blob) < HEADER_STRUCT.size:
        raise ValueError("Carrier does not contain a vstego payload (too short).")
    magic, flags, length, crc = HEADER_STRUCT.unpack(blob[: HEADER_STRUCT.size])
    if magic != MAGIC:
        raise ValueError(
            "No vstego payload found -- wrong key, wrong carrier, or nothing hidden here."
        )
    body = blob[HEADER_STRUCT.size : HEADER_STRUCT.size + length]
    if len(body) != length:
        raise ValueError("Carrier was truncated -- payload is incomplete.")
    if (zlib.crc32(body) & 0xFFFFFFFF) != crc:
        raise ValueError("CRC32 mismatch -- wrong key or carrier was modified/re-encoded.")
    if flags & FLAG_COMPRESSED:
        body = zlib.decompress(body)
    return body


def bytes_to_bits(data: bytes) -> np.ndarray:
    arr = np.frombuffer(data, dtype=np.uint8)
    return np.unpackbits(arr)


def bits_to_bytes(bits: np.ndarray) -> bytes:
    return np.packbits(bits).tobytes()


@dataclass
class EmbedPlan:
    """Which flat-array byte indices get touched, and in what order."""
    indices: np.ndarray  # dtype=int64, length == number of bits to write
    bit_depth: int


def build_plan(seed: bytes, carrier_len: int, n_bits: int, bit_depth: int = DEFAULT_BIT_DEPTH) -> EmbedPlan:
    total_capacity = capacity_bits(carrier_len, bit_depth)
    if n_bits > total_capacity:
        raise CapacityError(
            f"Payload needs {n_bits} bits but the carrier only offers "
            f"{total_capacity} usable bits ({n_bits - total_capacity} bits short). "
            f"Use a larger/longer carrier, a higher bit_depth, or a smaller secret."
        )
    # Each "slot" is one bit position: slot index // bit_depth is the
    # carrier byte, slot index % bit_depth is which low bit of that byte.
    perm = _prng_permutation(seed, total_capacity)[:n_bits]
    return EmbedPlan(indices=perm, bit_depth=bit_depth)


def embed_bits(carrier: np.ndarray, plan: EmbedPlan, bits: np.ndarray) -> None:
    """In-place: write `bits` into `carrier` (flat uint8 array) per plan."""
    byte_idx = plan.indices // plan.bit_depth
    bit_pos = (plan.indices % plan.bit_depth).astype(np.uint8)
    mask = (np.uint8(1) << bit_pos)
    # ufunc.at applies every update even when byte_idx repeats (bit_depth > 1);
    # plain fancy-index assignment would keep only the last write to a byte.
    np.bitwise_and.at(carrier, byte_idx, ~mask)
    np.bitwise_or.at(carrier, byte_idx, bits.astype(np.uint8) << bit_pos)


def extract_bits(carrier: np.ndarray, plan: EmbedPlan) -> np.ndarray:
    byte_idx = plan.indices // plan.bit_depth
    bit_pos = (plan.indices % plan.bit_depth).astype(np.uint8)
    return (carrier[byte_idx] >> bit_pos) & 1


def embed_bytes_in_flat_carrier(
    carrier: np.ndarray, payload: bytes, key: str | bytes | None, bit_depth: int = DEFAULT_BIT_DEPTH
) -> None:
    """
    carrier: flat, mutable, uint8 numpy array (a view over pixel data).
    payload: raw bytes to hide (already packed with pack_payload by caller,
             OR pass raw bytes and let this function pack them).
    """
    seed = key_to_seed(key)
    blob = pack_payload(payload)
    bits = bytes_to_bits(blob)
    plan = build_plan(seed, carrier.size, bits.size, bit_depth)
    embed_bits(carrier, plan, bits)


def extract_bytes_from_flat_carrier(
    carrier: np.ndarray, key: str | bytes | None, bit_depth: int = DEFAULT_BIT_DEPTH
) -> bytes:
    """
    Extraction is two-pass because we don't know the payload length until
    we've read the header: first pull HEADER_BITS worth of bits (always
    at the *start* of the seeded walk, since build_plan with a smaller
    n_bits is a prefix of the walk with a larger one), decode the length,
    then pull the rest.
    """
    seed = key_to_seed(key)
    header_plan = build_plan(seed, carrier.size, HEADER_BITS, bit_depth)
    header_bits = extract_bits(carrier, header_plan)
    header_bytes = bits_to_bytes(header_bits)
    magic, flags, length, crc = HEADER_STRUCT.unpack(header_bytes)
    if magic != MAGIC:
        raise ValueError(
            "No vstego payload found -- wrong key, wrong carrier, or nothing hidden here."
        )
    total_bits = HEADER_BITS + length * 8
    full_plan = build_plan(seed, carrier.size, total_bits, bit_depth)
    full_bits = extract_bits(carrier, full_plan)
    full_bytes = bits_to_bytes(full_bits)
    return unpack_payload(full_bytes)
