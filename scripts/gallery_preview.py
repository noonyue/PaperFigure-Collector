"""Prepare offline content-addressed previews, with exact-byte local originals."""
from __future__ import annotations

import hashlib
import io
from pathlib import Path, PureWindowsPath

import pymupdf
from PIL import Image, ImageOps, UnidentifiedImageError

from records import AssetRendition
from vor_audit import SHA256_RE

MAX_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 40_000_000
BROWSER_IMAGES = {"png", "jpeg", "gif", "webp"}
RASTER = BROWSER_IMAGES | {"tiff", "bmp"}


def resolve_media(root: Path, value: str) -> Path:
    win = PureWindowsPath(value)
    if (not value or win.anchor or ".." in win.parts or ":" in value or
            any(ord(char) < 32 for char in value)):
        raise ValueError("Invalid or escaping asset path")
    path = (root / Path(*win.parts)).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Asset path escapes archive")
    return path


def derivative(raw: bytes) -> tuple[bytes | None, str]:
    if raw.startswith(b"%PDF-"):
        with pymupdf.open(stream=raw, filetype="pdf") as pdf:
            if pdf.needs_pass or len(pdf) == 0:
                return None, "pdf"
            page = pdf[0]
            width, height = page.rect.width, page.rect.height
            if min(width, height) <= 0:
                return None, "pdf"
            scale = min(1.5, 600 / max(width, height))
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), annots=False, alpha=False)
            return pixmap.tobytes("png"), "pdf"
    try:
        with Image.open(io.BytesIO(raw), formats=[x.upper() for x in sorted(RASTER)]) as image:
            fmt = image.format.lower()
            if image.width * image.height > MAX_PIXELS:
                return None, fmt
            thumb = ImageOps.exif_transpose(image)
            thumb.thumbnail((600, 600))
            encoded = io.BytesIO()
            thumb.convert("RGBA").save(encoded, "PNG")
            return encoded.getvalue(), fmt
    except UnidentifiedImageError:
        return None, "unknown"


class PreviewCache:
    def __init__(self, output: Path):
        self.output = output
        self.content = {}
        for folder in ("previews", "originals"):
            (output / "assets" / folder).mkdir(parents=True, exist_ok=True)

    def prepare(self, asset: AssetRendition, root: Path, *, blocked: bool = False) -> dict:
        result = {"verified": False, "preview": None, "original": None, "enlarge": None,
                  "preview_kind": None, "reason": None}
        if not asset.file_path:
            return {**result, "reason": "no_local_file"}
        if blocked:
            return {**result, "reason": "local_use_restricted"}
        try:
            path = resolve_media(root, asset.file_path)
            if not path.is_file():
                return {**result, "reason": "missing_file"}
            if path.stat().st_size > MAX_BYTES:
                return {**result, "reason": "asset_size_limit"}
            with path.open("rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                return {**result, "reason": "asset_size_limit"}
            digest = hashlib.sha256(raw).hexdigest()
            if not asset.sha256 or not SHA256_RE.fullmatch(asset.sha256) or digest != asset.sha256.lower():
                return {**result, "reason": "sha256_unverified"}
        except (OSError, ValueError, RuntimeError):
            return {**result, "reason": "unsafe_or_unreadable_path"}
        if digest not in self.content:
            try:
                thumbnail, fmt = derivative(raw)
            except (ValueError, OSError, RuntimeError, Image.DecompressionBombError):
                thumbnail, fmt = None, "unknown"
            ext = fmt if fmt in RASTER | {"pdf"} else "bin"
            original = f"assets/originals/{digest}.{ext}"
            (self.output / original).write_bytes(raw)
            preview = None
            if thumbnail:
                preview = f"assets/previews/{digest}.png"
                (self.output / preview).write_bytes(thumbnail)
            self.content[digest] = {
                "verified": True, "preview": preview, "original": original,
                "enlarge": original if preview and fmt in BROWSER_IMAGES else preview,
                "preview_kind": "generated_preview" if preview else None,
                "detected_format": fmt if fmt != "unknown" else None,
                "reason": None if preview else "preview_unavailable",
            }
        return self.content[digest].copy()
