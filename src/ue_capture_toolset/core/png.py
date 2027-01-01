"""Minimal 8-bit PNG reader and writer built on the standard library."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

from .errors import CaptureError

__all__ = [
    "MAX_DIMENSION",
    "MAX_FILE_BYTES",
    "MAX_PIXELS",
    "Image",
    "decode_png",
    "encode_png",
]

MAX_FILE_BYTES = 256 * 1024 * 1024
MAX_PIXELS = 64_000_000
MAX_DIMENSION = 32768
SIGNATURE = bytes.fromhex("89504e470d0a1a0a")
_CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}
_COLOR_TYPES = {1: 0, 2: 4, 3: 2, 4: 6}


def _bad(message: str) -> CaptureError:
    return CaptureError("invalid_png", message)


@dataclass(frozen=True)
class Image:
    """Raw 8-bit pixels: ``channels`` is 1 (gray), 2 (gray+alpha), 3 (RGB) or 4 (RGBA)."""

    width: int
    height: int
    channels: int
    data: bytes

    def to_rgba(self) -> bytes:
        """Return the pixels as RGBA bytes (alpha 255 when the image has none)."""
        c = self.channels
        d = self.data
        if c == 4:
            return d
        n = self.width * self.height
        out = bytearray(n * 4)
        out[3::4] = bytes([255]) * n
        if c == 3:
            out[0::4] = d[0::3]
            out[1::4] = d[1::3]
            out[2::4] = d[2::3]
            return bytes(out)
        gray = d if c == 1 else d[0::2]
        out[0::4] = gray
        out[1::4] = gray
        out[2::4] = gray
        if c == 2:
            out[3::4] = d[1::2]
        return bytes(out)


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _predict(kind: int, a: int, b: int, c: int) -> int:
    if kind == 0:
        return 0
    if kind == 1:
        return a
    if kind == 2:
        return b
    if kind == 3:
        return (a + b) // 2
    return _paeth(a, b, c)


def _unfilter(raw: bytes, width: int, height: int, channels: int) -> bytes:
    stride = width * channels
    out = bytearray(height * stride)
    prev = bytearray(stride)
    pos = 0
    for y in range(height):
        kind = raw[pos]
        if kind > 4:
            raise _bad("unknown PNG filter type")
        line = bytearray(raw[pos + 1 : pos + 1 + stride])
        pos += 1 + stride
        if kind:
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                c = prev[i - channels] if i >= channels else 0
                line[i] = (line[i] + _predict(kind, a, prev[i], c)) & 255
        out[y * stride : (y + 1) * stride] = line
        prev = line
    return bytes(out)


def decode_png(data: bytes) -> Image:
    """Decode a non-interlaced 8-bit gray, gray+alpha, RGB or RGBA PNG.

    Raises:
        CaptureError: ``invalid_png`` for damaged data, ``unsupported_png`` for other formats.
    """
    if len(data) > MAX_FILE_BYTES:
        raise _bad("PNG data is too large")
    if data[:8] != SIGNATURE:
        raise _bad("not a PNG file")
    pos = 8
    header: tuple[int, ...] | None = None
    idat = bytearray()
    while pos < len(data):
        if pos + 12 > len(data):
            raise _bad("truncated PNG chunk")
        length = int.from_bytes(data[pos : pos + 4], "big")
        kind = data[pos + 4 : pos + 8]
        end = pos + 8 + length
        if end + 4 > len(data):
            raise _bad("truncated PNG chunk")
        body = data[pos + 8 : end]
        if zlib.crc32(kind + body) != int.from_bytes(data[end : end + 4], "big"):
            raise _bad("PNG chunk checksum mismatch")
        pos = end + 4
        if header is None and kind != b"IHDR":
            raise _bad("PNG must start with IHDR")
        if kind == b"IHDR":
            if header is not None or len(body) != 13:
                raise _bad("bad PNG header")
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
    if header is None or not idat:
        raise _bad("PNG has no image data")
    width, height, depth, color, method, filtering, interlace = header
    if not (1 <= width <= MAX_DIMENSION and 1 <= height <= MAX_DIMENSION):
        raise _bad("PNG dimensions out of range")
    if width * height > MAX_PIXELS:
        raise _bad("PNG has too many pixels")
    if method != 0 or filtering != 0:
        raise _bad("unknown PNG compression or filter method")
    if depth != 8:
        raise CaptureError("unsupported_png", f"only 8 bits per channel are supported, got {depth}")
    if color not in _CHANNELS:
        raise CaptureError("unsupported_png", f"PNG colour type {color} is not supported")
    if interlace != 0:
        raise CaptureError("unsupported_png", "interlaced PNG is not supported")
    channels = _CHANNELS[color]
    expected = height * (1 + width * channels)
    try:
        raw = zlib.decompressobj().decompress(bytes(idat), expected + 1)
    except zlib.error as exc:
        raise _bad("PNG image data cannot be decompressed") from exc
    if len(raw) != expected:
        raise _bad("PNG image data has the wrong size")
    return Image(width, height, channels, _unfilter(raw, width, height, channels))


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def encode_png(width: int, height: int, channels: int, data: bytes, filter_type: int = 0) -> bytes:
    """Encode 8-bit pixels as a PNG using one PNG filter type (0 to 4) for every row.

    Raises:
        CaptureError: ``invalid_png`` when the arguments do not describe the data.
    """
    if channels not in _COLOR_TYPES or not 0 <= filter_type <= 4:
        raise _bad("unsupported channel count or filter type")
    if width < 1 or height < 1 or len(data) != width * height * channels:
        raise _bad("pixel data does not match the dimensions")
    stride = width * channels
    rows = bytearray()
    prev = bytes(stride)
    for y in range(height):
        line = data[y * stride : (y + 1) * stride]
        rows.append(filter_type)
        for i, value in enumerate(line):
            a = line[i - channels] if i >= channels else 0
            c = prev[i - channels] if i >= channels else 0
            rows.append((value - _predict(filter_type, a, prev[i], c)) & 255)
        prev = line
    header = struct.pack(">IIBBBBB", width, height, 8, _COLOR_TYPES[channels], 0, 0, 0)
    return (
        SIGNATURE
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(bytes(rows)))
        + _chunk(b"IEND", b"")
    )
