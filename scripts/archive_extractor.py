"""Inspect ZIP members without extracting publisher-controlled paths to disk."""
from __future__ import annotations

import io
import re
import stat
import unicodedata
from dataclasses import dataclass
from pathlib import PurePosixPath
from zipfile import ZipFile, ZipInfo


@dataclass(frozen=True)
class Limits:
    member_bytes: int = 24 * 1024**2
    total_bytes: int = 96 * 1024**2
    ratio: int = 250
    depth: int = 2
    count: int = 1000

    def __post_init__(self):
        if min(self.member_bytes, self.total_bytes, self.ratio, self.count) < 1 or self.depth < 0:
            raise ValueError("Invalid archive limits")


class Budget:
    def __init__(self, limits: Limits):
        self.limits = limits
        self.bytes = self.count = 0

    def read(self, raw: bytes, depth: int = 0) -> dict[str, bytes]:
        if depth > self.limits.depth:
            raise ValueError("Archive nesting limit")
        with ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            self.count += len(entries)
            if self.count > self.limits.count:
                raise ValueError("Archive member count limit")
            seen = set()
            sizes = 0
            for entry in entries:
                key = check_name(entry)
                if key in seen:
                    raise ValueError("Duplicate archive member")
                seen.add(key)
                if entry.file_size > self.limits.member_bytes:
                    raise ValueError("Archive member size limit")
                if entry.file_size > max(1, entry.compress_size) * self.limits.ratio:
                    raise ValueError("Archive expansion ratio limit")
                sizes += entry.file_size
            if self.bytes + sizes > self.limits.total_bytes:
                raise ValueError("Archive total expansion limit")
            self.bytes += sizes
            output = {}
            for entry in entries:
                if entry.is_dir():
                    continue
                with archive.open(entry) as stream:
                    value = stream.read(entry.file_size + 1)
                if len(value) != entry.file_size:
                    raise ValueError("Archive member size mismatch")
                output[entry.filename] = value
            return output


def check_name(entry: ZipInfo) -> str:
    original = entry.orig_filename
    text = unicodedata.normalize("NFKC", original.rstrip("/"))
    parts = text.split("/")
    if (not text or len(text) > 512 or re.search(r'[\x00-\x1f\x7f\\:*?"<>|]', text)
            or any(unicodedata.category(c) in {"Cc", "Cf"} for c in text)
            or any(not p or p in {".", ".."} or p.endswith((" ", ".")) or
                   re.fullmatch(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", p, re.I)
                   for p in parts)):
        raise ValueError("Unsafe archive member name")
    mode = stat.S_IFMT(entry.external_attr >> 16)
    if mode not in {0, stat.S_IFREG, stat.S_IFDIR} or entry.flag_bits & 1:
        raise ValueError("Archive link, special or encrypted member")
    return str(PurePosixPath(text)).casefold()
