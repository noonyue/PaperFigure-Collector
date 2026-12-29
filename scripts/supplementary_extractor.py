#!/usr/bin/env python3
"""Extract a local supplementary attachment into a Phase 2A inventory."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile

from PIL import Image, UnidentifiedImageError
from lxml.etree import XMLSyntaxError

from archive_extractor import Budget, Limits
from attachment_inventory import IMAGE_SUFFIXES, attachment_references, register
from document_asset_extractor import office_assets
from figure_audit import audit
from inventory import Inventory, read_expected_index
from pdf_asset_extractor import pdf_assets
from records import ArticleRevision, AssetRendition, FigureRecord, file_sha256, read_json, stable_id, write_json
from rights import attachment_rights
from supplementary_caption_matcher import parse

OFFICE = {".docx", ".xlsx", ".pptx"}
METHODS_DERIVED = {"pdf_crop", "pdf_page_render", "pdf_vector_region"}


def objects(name, raw, budget, *, depth=0, crops=None, dpi=144, render_fallback=False):
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf":
        yield from pdf_assets(raw, crops=crops, dpi=dpi, render_fallback=render_fallback)
    elif suffix in OFFICE:
        yield from office_assets(budget.read(raw, depth), suffix)
    elif suffix == ".zip":
        for member, payload in budget.read(raw, depth).items():
            try:
                for obj in objects(member, payload, budget, depth=depth+1):
                    yield {**obj, "locator": f"{member} → {obj['locator']}",
                           "member_chain": [member, *obj.get("member_chain", [])],
                           "member_sha256_chain": [hashlib.sha256(payload).hexdigest(),
                                                   *obj.get("member_sha256_chain", [])]}
            except (ValueError, RuntimeError, KeyError, OSError, BadZipFile, XMLSyntaxError) as error:
                yield dict(method="parse_error", locator=member, error=str(error))
    elif suffix in IMAGE_SUFFIXES:
        metadata = {}
        if suffix not in {".svg", ".eps", ".emf", ".wmf"}:
            with Image.open(io.BytesIO(raw)) as image:
                metadata.update(width=image.width, height=image.height, unit="px",
                                colorspace=image.mode, alpha="A" in image.getbands())
                image.verify()
        yield dict(data=raw, format=suffix[1:], method="original_file", locator=name, **metadata)


def store_bytes(root: Path, data: bytes, suffix: str, digest: str) -> str:
    if not re.fullmatch("[a-z0-9]{1,10}", suffix):
        raise ValueError("Unexpected output extension")
    folder = root / "objects"
    folder.mkdir(exist_ok=True)
    if folder.resolve() != folder:
        raise ValueError("Output object directory redirects outside its expected location")
    path = folder / f"{digest}.{suffix}"
    with NamedTemporaryFile(dir=folder, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(data)
    try:
        try:
            os.link(temp, path)
        except FileExistsError:
            if path.is_symlink() or not path.is_file() or file_sha256(path) != digest:
                raise ValueError(f"Output cache checksum mismatch: {path.name}") from None
    finally:
        temp.unlink(missing_ok=True)
    return path.relative_to(root).as_posix()


def extract(revision: ArticleRevision, source: Path, output: Path, *, limits=Limits(),
            source_url=None, expected_sha256=None, attachment_license=None, article_license=None,
            third_party=None, access_basis=None, jats=None, crops=None, dpi=144, render_fallback=False) -> Inventory:
    source = source.resolve(strict=True)
    output = output.resolve()
    if source.is_relative_to(output):
        raise ValueError("Select an output directory distinct from the source archive")
    attachment, raw = register(revision, source, max_bytes=limits.member_bytes, source_url=source_url,
                               expected_sha256=expected_sha256, license_ref=attachment_license, access_basis=access_basis)
    official_caption = None
    if jats is not None:
        matching = [ref for ref in attachment_references(jats) if ref["reference"] == source.name]
        if len(matching) == 1 and matching[0]["label"]:
            ref = matching[0]
            official_caption = parse(f"{ref['label']}. {ref['caption']}", f"JATS attachment {ref['id'] or source.name}")
    linked_jats = bool(jats and revision.xml_sha256 and hashlib.sha256(jats).hexdigest() == revision.xml_sha256)
    output.mkdir(parents=True, exist_ok=True)
    key = attachment.attachment_id.split(":")[-1]
    result_path = output / f"{key}.inventory.json"
    operation = stable_id("extraction", attachment.attachment_id, revision.xml_sha256,
                          revision.doi, revision.version_kind, attachment_license, article_license, third_party, access_basis,
                          hashlib.sha256(jats).hexdigest() if jats else None,
                          crops, dpi, render_fallback, vars(limits))
    def read_cached():
        if result_path.is_symlink():
            raise ValueError("Inventory path must not be a symbolic link")
        existing = read_json(result_path)
        if existing.get("extraction_run") == operation:
            cached = Inventory.from_dict(existing)
            for asset in cached.assets:
                target = output / asset.file_path
                if (not target.is_relative_to(output / "objects") or target.resolve() != target
                        or file_sha256(target) != asset.sha256):
                    raise ValueError("Cached asset checksum mismatch")
            return cached
        raise ValueError("Extraction options changed. Use a separate output directory")

    if result_path.exists() or result_path.is_symlink():
        return read_cached()

    figures, assets, rights = {}, [], []
    errors = []
    completed = 0
    now = datetime.now(timezone.utc).isoformat()
    try:
        emitted = objects(source.name, raw, Budget(limits), crops=crops, dpi=dpi,
                          render_fallback=render_fallback)
        output_bytes = 0
        for index, obj in enumerate(emitted, 1):
            if index > limits.count:
                raise ValueError("Extracted object count limit")
            data = obj.pop("data", None)
            if data is None:
                errors.append(f"{obj['locator']}: {obj.get('error', obj['method'])}")
                continue
            output_bytes += len(data)
            if len(data) > limits.member_bytes or output_bytes > limits.total_bytes:
                raise ValueError("Extracted output size limit")
            digest = hashlib.sha256(data).hexdigest()
            path = store_bytes(output, data, obj["format"], digest)
            caption = obj.pop("caption", None)
            direct = obj["method"] == "original_file" and not obj.get("member_chain")
            authoritative = bool(direct and official_caption and linked_jats)
            if direct and official_caption:
                caption = official_caption
            category = caption.category if caption else "unclassified"
            # A shared caption identifies a single parent. Its assets may span pages.
            signature = ((category, caption.label, None if len(caption.panels) == 1 else caption.source)
                         if caption else (category, index))
            parent = stable_id("figure", attachment.attachment_id, signature)
            status = "matched" if authoritative else "needs_review"
            if parent not in figures:
                figures[parent] = FigureRecord(
                    parent, revision.revision_id, category, role="supplementary_attachment",
                    source_label=caption.raw_label if caption else None,
                    canonical_label=caption.label if caption else None,
                    caption=caption.text if caption else None, caption_source=caption.source if caption else None,
                    source_locator=obj["locator"], evidence_url=source_url, detection_status=status,
                    attachment_id=attachment.attachment_id, label_source="jats_attachment" if authoritative else "inferred",
                )
            figure = parent
            if caption and len(caption.panels) == 1:
                panel = caption.panels[0]
                figure = stable_id("panel", parent, panel)
                figures.setdefault(figure, replace(
                    figures[parent], figure_id=figure, parent_figure_id=parent,
                    source_label=caption.raw_label, caption=caption.text, caption_source=caption.source,
                    panel_id=panel, canonical_label=caption.label+panel,
                ))
            asset_id = stable_id("asset", attachment.attachment_id, index, obj["locator"], digest)
            method = obj["method"]
            derived = method in METHODS_DERIVED
            provenance = {**obj, "attachment_id": attachment.attachment_id, "attachment_sha256": attachment.sha256,
                          "derived": derived, "source_quality": method, "output_sha256": digest, "extracted_at": now,
                          "original_object_sha256": obj.get("object_sha256") or (digest if not derived else None),
                          "derived_image_sha256": digest if derived else None,
                          "review_required": not authoritative,
                          "caption_source": caption.source if caption else None,
                          "match_confidence": "verified_source" if authoritative else "candidate" if caption else "unknown",
                          "candidate_panels": (caption.panels or tuple(dict.fromkeys(
                              match.lower() for match in re.findall(r"\(([A-Z])\)", caption.text)))) if caption else (),
                          "attachment_license_ref": attachment_license}
            assets.append(AssetRendition(
                asset_id, figure, source_reference=obj["locator"], source_url=source_url,
                format=obj["format"], width=obj.get("width"), height=obj.get("height"),
                dimension_unit=obj.get("unit"), dpi=obj.get("dpi"), quality_claim=method,
                quality_evidence=obj["locator"], file_path=path, file_size=len(data), sha256=digest,
                status="downloaded", acquisition_method=method, source_doi=revision.doi,
                provenance=provenance,
            ))
            rights.append(attachment_rights(figure, asset_id, attachment, article_license=article_license,
                                            third_party=third_party, derived=derived))
            completed += 1
    except (ValueError, RuntimeError, KeyError, OSError, BadZipFile, XMLSyntaxError, UnidentifiedImageError) as error:
        errors.append(str(error))
    supported = {".pdf", ".zip"} | OFFICE | IMAGE_SUFFIXES
    if source.suffix.lower() not in supported:
        status = "unsupported"
        errors.append(f"No extractor for {source.suffix}")
    elif errors:
        status = "partial" if completed else "failed"
    else:
        status = "extracted" if completed else "no_extractable_objects"
    inventory = Inventory(revision, list(figures.values()), assets,
                          [replace(attachment, extraction_status=status, extraction_errors=tuple(errors))], rights)
    with NamedTemporaryFile(dir=output, delete=False) as handle:
        snapshot = Path(handle.name)
    try:
        write_json(snapshot, {**inventory.to_dict(), "extraction_run": operation})
        try:
            os.link(snapshot, result_path)
        except FileExistsError:
            return read_cached()
    finally:
        snapshot.unlink(missing_ok=True)
    return inventory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True, type=Path, help="ArticleRevision JSON")
    parser.add_argument("--attachment", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--source-url")
    parser.add_argument("--attachment-license")
    parser.add_argument("--article-license")
    parser.add_argument("--access-basis")
    parser.add_argument("--third-party", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--jats", type=Path)
    parser.add_argument("--crop", action="append", nargs=5, metavar=("PAGE", "X0", "Y0", "X1", "Y1"))
    parser.add_argument("--dpi", default=144, type=int)
    parser.add_argument("--render-fallback", action="store_true")
    parser.add_argument("--expected-index", type=Path)
    parser.add_argument("--member-bytes", type=int, default=Limits().member_bytes)
    parser.add_argument("--total-bytes", type=int, default=Limits().total_bytes)
    parser.add_argument("--ratio", type=int, default=Limits().ratio)
    parser.add_argument("--depth", type=int, default=Limits().depth)
    parser.add_argument("--count", type=int, default=Limits().count)
    args = parser.parse_args()
    try:
        revision = ArticleRevision(**read_json(args.revision))
        crops = {}
        for page, *coords in args.crop or ():
            crops.setdefault(int(page), []).append(tuple(map(float, coords)))
        if args.jats and args.jats.stat().st_size > args.member_bytes:
            raise ValueError("JATS evidence exceeds input size limit")
        inv = extract(revision, args.attachment, args.output,
                      limits=Limits(args.member_bytes, args.total_bytes, args.ratio, args.depth, args.count),
                      source_url=args.source_url, expected_sha256=args.sha256,
                      attachment_license=args.attachment_license, article_license=args.article_license,
                      third_party=args.third_party, access_basis=args.access_basis,
                      jats=args.jats.read_bytes() if args.jats else None, crops=crops, dpi=args.dpi,
                      render_fallback=args.render_fallback)
        attachment = inv.attachments[0]
        key = attachment.attachment_id.split(":")[-1]
        result = {"inventory": str(args.output / f"{key}.inventory.json"),
                  "status": attachment.extraction_status, "assets": len(inv.assets)}
        if args.expected_index:
            index = read_expected_index(args.expected_index)
            expected = index[(revision.doi.casefold(), revision.revision_id)]
            # An attachment cannot establish completeness for the rest of the article.
            figures = tuple(row for row in expected.figures if row.attachment_id == attachment.attachment_id)
            scope = {category: replace(value, status="partial") for category, value in expected.scope.items()
                     if any(row.category == category for row in figures)}
            if not scope:
                raise ValueError("No independent expected rows for this attachment")
            report = audit(replace(expected, figures=figures, scope=scope), inv, args.output)
            report_file = args.output / f"{key}.audit.json"
            write_json(report_file, report.to_dict())
            result["audit"] = str(report_file)
        print(json.dumps(result))
    except (ValueError, TypeError, KeyError, OSError, XMLSyntaxError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
