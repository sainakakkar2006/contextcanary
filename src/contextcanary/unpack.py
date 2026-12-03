"""Undo the compression on a request or response body.

Apps often compress what they send, and a canary inside a gzip body is just
noise until it is unpacked. unpack() returns the body as it was sent plus every
version it could decompress, so the matcher can search all of them.

How each format is spotted:
  gzip     starts with the bytes 1f 8b
  zlib     a valid two-byte zlib header (first byte 0x?8, header divisible by 31)
  deflate  raw deflate has no header, so only tried when Content-Encoding says deflate
  zstd     starts with 28 b5 2f fd (needs Python 3.14+ or the zstandard package)
  br       brotli has no header either, so only tried when Content-Encoding says br
           (needs the brotli package)

A tiny compressed body can unpack into gigabytes (a "zip bomb"), so every
decompressor stops after max_output bytes.
"""

import io
import zlib

MAX_OUTPUT = 32 * 1024 * 1024  # 32 MiB per decompressed layer

try:  # Python 3.14+
    from compression import zstd as _std_zstd
except ImportError:
    _std_zstd = None

try:
    import zstandard as _zstandard
except ImportError:
    _zstandard = None

try:
    import brotli as _brotli
except ImportError:
    _brotli = None

ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


def has_zstd():
    return _std_zstd is not None or _zstandard is not None


def has_brotli():
    return _brotli is not None


def _inflate(data, wbits, max_output):
    """Decompress gzip (wbits=31), zlib (15) or raw deflate (-15), capped at max_output.

    A cut-off body (for example a capture that stopped early) still gives back
    whatever could be decompressed. An empty result counts as nothing found.
    """
    try:
        return zlib.decompressobj(wbits).decompress(data, max_output) or None
    except zlib.error:
        return None


def _unzstd(data, max_output):
    try:
        if _std_zstd is not None:
            return _std_zstd.ZstdDecompressor().decompress(data, max_length=max_output)
        if _zstandard is not None:
            reader = _zstandard.ZstdDecompressor().stream_reader(io.BytesIO(data))
            return reader.read(max_output)
    except Exception:  # each library raises its own error type
        return None
    return None


def _unbrotli(data, max_output):
    try:
        return _brotli.decompress(data)[:max_output]
    except Exception:
        return None


def _looks_like_zlib(data):
    return len(data) >= 2 and data[0] & 0x0F == 8 and ((data[0] << 8) | data[1]) % 31 == 0


def _decode_once(data, hint, max_output):
    """Yield (name, bytes) for every way this body can be decompressed one level."""
    if data[:2] == b"\x1f\x8b":
        out = _inflate(data, 31, max_output)
        if out is not None:
            yield "gzip", out
    if _looks_like_zlib(data):
        out = _inflate(data, 15, max_output)
        if out is not None:
            yield "zlib", out
    if "deflate" in hint and not _looks_like_zlib(data):
        out = _inflate(data, -15, max_output)
        if out is not None:
            yield "deflate", out
    if data[:4] == ZSTD_MAGIC and has_zstd():
        out = _unzstd(data, max_output)
        if out is not None:
            yield "zstd", out
    if "br" in hint and has_brotli():
        out = _unbrotli(data, max_output)
        if out is not None:
            yield "br", out


def unpack(body, content_encoding=None, max_depth=2, max_output=MAX_OUTPUT):
    """Return [(layer_name, bytes)], starting with ("raw", body).

    Layers can stack, for example "gzip+gzip" for a gzip file sent with gzip
    transfer encoding. max_depth limits how many levels are tried.
    """
    hints = [h.strip() for h in (content_encoding or "").lower().split(",")]
    layers = [("raw", body)]
    frontier = [("raw", body)]
    for depth in range(max_depth):
        next_frontier = []
        for name, data in frontier:
            hint = hints if depth == 0 else []
            for decoder, out in _decode_once(data, hint, max_output):
                label = decoder if name == "raw" else f"{name}+{decoder}"
                next_frontier.append((label, out))
        layers.extend(next_frontier)
        frontier = next_frontier
    return layers
