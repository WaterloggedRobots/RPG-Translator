"""RGSS encrypted archives.

* ``Game.rgssad`` (XP) and ``Game.rgss2a`` (VX): RGSSAD version 1.
* ``Game.rgss3a`` (VX Ace): RGSSAD version 3.

The game reads loose files from its folder when the archive is missing, so
:func:`extract` writes every entry to the game folder and the caller renames
the archive out of the way. Nothing is ever repacked.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

MASK = 0xFFFFFFFF


@dataclass
class Entry:
    name: str  # forward slashes, e.g. "Data/Map001.rvdata2"
    offset: int
    size: int
    key: int


def _xor_data(data: bytes, key: int) -> bytes:
    out = bytearray(len(data))
    n4 = len(data) - len(data) % 4
    for i in range(0, n4, 4):
        (v,) = struct.unpack_from("<I", data, i)
        struct.pack_into("<I", out, i, v ^ key)
        key = (key * 7 + 3) & MASK
    kb = struct.pack("<I", key)
    for j, i in enumerate(range(n4, len(data))):
        out[i] = data[i] ^ kb[j]
    return bytes(out)


def _decode_name(raw: bytes) -> str:
    for enc in ("utf-8", "cp932"):
        try:
            return raw.decode(enc).replace("\\", "/")
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1").replace("\\", "/")


def read_index(buf: bytes) -> list[Entry]:
    if buf[:7] != b"RGSSAD\0":
        raise ValueError("not an RGSS archive")
    version = buf[7]
    if version == 1:
        return _index_v1(buf)
    if version == 3:
        return _index_v3(buf)
    raise ValueError(f"unsupported RGSS archive version {version}")


def _index_v1(buf: bytes) -> list[Entry]:
    key = 0xDEADCAFE
    pos = 8
    entries = []
    while pos + 4 <= len(buf):
        (n,) = struct.unpack_from("<I", buf, pos)
        pos += 4
        n ^= key
        key = (key * 7 + 3) & MASK
        if n > len(buf) - pos:
            raise ValueError("corrupt RGSSAD v1 index")
        name = bytearray(buf[pos:pos + n])
        pos += n
        for i in range(n):
            name[i] ^= key & 0xFF
            key = (key * 7 + 3) & MASK
        (size,) = struct.unpack_from("<I", buf, pos)
        pos += 4
        size ^= key
        key = (key * 7 + 3) & MASK
        entries.append(Entry(_decode_name(bytes(name)), pos, size, key))
        pos += size
    return entries


def _index_v3(buf: bytes) -> list[Entry]:
    (seed,) = struct.unpack_from("<I", buf, 8)
    key = (seed * 9 + 3) & MASK
    kb = struct.pack("<I", key)
    pos = 12
    entries = []
    while pos + 16 <= len(buf):
        off, size, fkey, n = struct.unpack_from("<4I", buf, pos)
        pos += 16
        off ^= key
        if off == 0:
            break
        size ^= key
        fkey ^= key
        n ^= key
        raw = bytes(b ^ kb[i % 4] for i, b in enumerate(buf[pos:pos + n]))
        pos += n
        entries.append(Entry(_decode_name(raw), off, size, fkey))
    return entries


def read_entry(buf: bytes, e: Entry) -> bytes:
    return _xor_data(buf[e.offset:e.offset + e.size], e.key)


def extract(archive: Path, dest: Path, only_data: bool = False,
            overwrite: bool = False) -> list[Path]:
    """Extract ``archive`` into ``dest``. Returns the files written."""
    buf = archive.read_bytes()
    written = []
    for e in read_index(buf):
        if only_data and not e.name.lower().startswith("data/"):
            continue
        rel = Path(*[p for p in e.name.split("/") if p not in ("", ".", "..")])
        out = dest / rel
        if out.exists() and not overwrite:
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(read_entry(buf, e))
        written.append(out)
    return written


def pack_v3(files: dict[str, bytes], seed: int = 0x12345678) -> bytes:
    """Build an RGSSAD v3 archive. Used by the tests."""
    key = (seed * 9 + 3) & MASK
    kb = struct.pack("<I", key)
    names = [(n, n.replace("/", "\\").encode("utf-8")) for n in files]
    index_size = 12 + sum(16 + len(raw) for _, raw in names) + 16
    out = bytearray(b"RGSSAD\0\x03" + struct.pack("<I", seed))
    data = bytearray()
    for i, (name, raw) in enumerate(names):
        fkey = (0x1000 + i * 77) & MASK
        off = index_size + len(data)
        payload = files[name]
        out += struct.pack("<4I", off ^ key, len(payload) ^ key, fkey ^ key, len(raw) ^ key)
        out += bytes(b ^ kb[j % 4] for j, b in enumerate(raw))
        data += _xor_data(payload, fkey)
    out += struct.pack("<4I", 0 ^ key, 0, 0, 0)
    return bytes(out + data)


def pack_v1(files: dict[str, bytes]) -> bytes:
    """Build an RGSSAD v1 archive. Used by the tests."""
    key = 0xDEADCAFE
    out = bytearray(b"RGSSAD\0\x01")
    for name, payload in files.items():
        raw = name.replace("/", "\\").encode("utf-8")
        out += struct.pack("<I", len(raw) ^ key)
        key = (key * 7 + 3) & MASK
        enc = bytearray(raw)
        for i in range(len(enc)):
            enc[i] ^= key & 0xFF
            key = (key * 7 + 3) & MASK
        out += enc
        out += struct.pack("<I", len(payload) ^ key)
        key = (key * 7 + 3) & MASK
        out += _xor_data(payload, key)
    return bytes(out)
