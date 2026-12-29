"""Read existing archives and expose inventories with gallery metadata."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlsplit

from catalog import extractor_type, records
from inventory import Inventory
from migrate_manifest import migrate
from records import SCHEMA_VERSION, file_sha256
from vor_audit import normalize_doi

INPUT_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError)


@dataclass(slots=True)
class GalleryInput:
    path: Path
    root: Path
    inventory: Inventory
    metadata: dict
    ga: dict
    audit: dict


def safe_url(value: object) -> str | None:
    if not isinstance(value, str) or not value or any(ord(char) <= 32 or char in '\\<>"' for char in value):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme in {"https", "http"} and parts.hostname and not (parts.username or parts.password):
            _ = parts.port
            return value
    except ValueError:
        pass
    return None


def doi_link(value: object) -> str | None:
    doi = normalize_doi(value)
    return f"https://doi.org/{quote(doi, safe='/')}" if doi else None


def extractor_manifest(path: Path, data: dict, kind: str) -> dict:
    """Adapt local evidence for migration, retaining unknown version and permissions."""
    source = data.get("base_url") or data.get("source") or data.get("input")
    name = Path(urlsplit(source).path).name if safe_url(source) else Path(source).name
    metadata = {"source": kind, "source_url": safe_url(source),
                "title": data.get("title") or f"Source file: {name or kind}"}
    figures = []
    for row in records(path, data):
        label = row["label"]
        locator = row["locator"]
        crop = row["method"] in {"PDF裁图", "pdf_rendered_crop"}
        category = "unclassified"
        for value in (row["caption"] or "", label or ""):
            if re.match(r"^(?:supplement(?:ary|al)?\b|fig(?:ure)?\.?\s*S\d+)", value, re.I):
                category = "supplementary"
                break
            if re.match(r"^(?:extended|ext\.?)[-_\s]*data\b", value, re.I):
                category = "extended_data"
                break
            if re.match(r"^(?:fig(?:ure)?\.?\s*|图\s*)\d+", value, re.I):
                category = "main"
                break
        status = "candidate_needs_review"
        images = []
        if row["status"] in {"ok", "verified"} and row["local_file"]:
            media = Path(row["local_file"])
            images.append({
                "file": media.relative_to(path.parent).as_posix(),
                "sha256": file_sha256(media), "format": media.suffix.lstrip(".").lower(),
                "reference": row["image_ref"], "source_url": safe_url(row["image_ref"]),
                "acquisition_method": "pdf_crop" if crop else row["method"],
                "status": "downloaded",
            })
            status = "downloaded"
        elif row["status"] in {"failed", "ok", "verified"}:
            status = "missing"
        figures.append({
            "label": label, "category": category, "label_source": kind,
            "caption": row["caption"], "caption_source": kind, "status": status,
            "locator": str(locator) if locator is not None else None, "images": images,
        })
    if not any(item["images"] for item in figures):
        metadata["collection_reason"] = "No confirmed local image. Check candidates and missing files."
    return {"metadata": metadata, "figures": figures}


def read_source(path: Path, media_root: Path | None = None) -> GalleryInput:
    raw = path.read_bytes()
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Expected an inventory or manifest object")
    if data.get("schema_version") == SCHEMA_VERSION and "revision" in data:
        inv = Inventory.from_dict(data)
        legacy = data.get("legacy_manifest") or {}
    else:
        kind = extractor_type(data)
        legacy = extractor_manifest(path.resolve(), data, kind) if kind else data
        if path.name == "graphical_abstract.json" and "figures" not in data:
            metadata = {"doi": data.get("doi"), **(data.get("metadata") or {})}
            legacy = {"metadata": metadata, "figures": [], "graphical_abstract": data}
        inv = migrate(legacy, hashlib.sha256(raw).hexdigest())
    for asset in inv.assets:
        if any(value is not None and not isinstance(value, str) for value in (asset.file_path, asset.sha256)):
            raise ValueError("Expected text media paths and SHA-256")
    md = {**(legacy.get("metadata") or {}), **(data.get("metadata") or {})}
    ga = data.get("graphical_abstract") or legacy.get("graphical_abstract") or {}
    audit = data.get("audit_result") or legacy.get("vor_audit") or {}
    if not isinstance(ga, dict) or not isinstance(audit, dict):
        raise ValueError("Expected Graphical Abstract and audit objects")
    if inv.revision.publication_date is not None and not isinstance(inv.revision.publication_date, str):
        raise ValueError("Publication date must be text")
    return GalleryInput(path, (media_root or path.parent).resolve(), inv, md, ga, audit)


def discover(specs: list[Path]) -> list[Path]:
    files, explicit = set(), set()
    for spec in specs:
        if spec.is_dir():
            for pattern in ("manifest.json", "metadata.json", "*.inventory.json", "inventory-*.json", "graphical_abstract.json"):
                files.update(path.resolve() for path in spec.rglob(pattern) if path.is_file()
                             and path.resolve().is_relative_to(spec.resolve()))
        else:
            files.add(spec.resolve())
            explicit.add(spec.resolve())
    preferred = []
    for path in sorted(files, key=str):
        if path.name == "metadata.json" and path not in explicit:
            try:
                if not extractor_type(json.loads(path.read_text(encoding="utf-8-sig"))):
                    continue
            except INPUT_ERRORS:
                # Let the normal input error report describe unreadable metadata.
                pass
        if path.name == "graphical_abstract.json" and path.with_name("manifest.json") in files:
            try:
                manifest = json.loads(path.with_name("manifest.json").read_text(encoding="utf-8-sig"))
                if manifest.get("graphical_abstract"):
                    continue
            except INPUT_ERRORS:
                pass
        preferred.append(path)
    return preferred
