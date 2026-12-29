#!/usr/bin/env python3
"""Read a v0.3 manifest and write a lossless, local v0.4 inventory."""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from dataclasses import fields, replace
from pathlib import Path

from inventory import Inventory, canonical_label, pmc_revision_id
from records import (
    CATEGORIES, EDITIONS, ArticleRevision, AssetRendition, AttachmentRecord,
    FigureRecord, RightsDecision, read_json, stable_id, write_json,
)
from vor_audit import VERIFIED_LABEL_SOURCES, normalize_doi


VERSION_MAP = {
    "published_in_pmc": "published", "published": "published",
    "author_manuscript": "author_manuscript", "reviewed_preprint": "reviewed_preprint",
}


def convert_revision(metadata: dict, manifest_digest: str) -> ArticleRevision:
    source_version = metadata.get("source_version")
    kind = VERSION_MAP.get(source_version, "unknown")
    doi = normalize_doi(metadata.get("doi"))
    accession = pmc_revision_id(metadata.get("selected_version"))
    if accession and metadata.get("pmcid") and (
            accession.split(":")[1].split(".")[0] != str(metadata["pmcid"]).upper()):
        accession = None
    identified = bool(doi and accession and kind in {"published", "author_manuscript"}
                      and (metadata.get("is_manuscript") is not True or kind == "author_manuscript"))
    key = accession if identified else stable_id("legacy", doi, kind, manifest_digest)
    if identified and kind == "author_manuscript":
        key = f"{key}:author_manuscript"
    return ArticleRevision(
        revision_id=key, version_kind=kind, doi=doi,
        pmid=str(metadata["pmid"]) if metadata.get("pmid") else None,
        pmcid=metadata.get("pmcid"), publisher=metadata.get("publisher"),
        journal=metadata.get("journal"), publication_date=metadata.get("publication_date"),
        source_id=metadata.get("source"), source_url=metadata.get("xml_url") or metadata.get("source_url"),
        xml_sha256=metadata.get("xml_sha256"), pdf_sha256=metadata.get("pdf_sha256"),
        observed_at=metadata.get("observed_at"), source_version=source_version,
        version_verified=identified,
    )


def convert_asset(figure_id: str, number: int, raw: dict, *, default_status: str = "unknown") -> AssetRendition:
    edition = raw.get("edition")
    return AssetRendition(
        asset_id=stable_id("asset", figure_id, number),
        figure_id=figure_id, source_reference=raw.get("reference"),
        source_url=raw.get("source_url"), format=raw.get("format"), width=raw.get("width"),
        height=raw.get("height"), dimension_unit=raw.get("dimension_unit"),
        dpi=raw.get("dpi") or (raw.get("pdf_crop") or {}).get("dpi"),
        edition=edition if edition in EDITIONS else "unspecified",
        quality_claim=raw.get("quality_claim") or raw.get("quality_tier"),
        quality_evidence=raw.get("quality_evidence"),
        file_path=raw.get("file"), file_size=raw.get("file_size"),
        sha256=raw.get("sha256"), downloaded_at=raw.get("downloaded_at"),
        status=raw.get("status") or default_status, source_version=raw.get("source_version"),
        source_version_id=raw.get("source_version_id"), source_doi=normalize_doi(raw.get("doi")),
        acquisition_method=raw.get("acquisition_method"), legacy_asset_license=raw.get("license"),
    )


def migrate(raw: dict, manifest_digest: str) -> Inventory:
    metadata = raw.get("metadata")
    if (not isinstance(metadata, dict) or not isinstance(raw.get("figures"), list)
            or raw.get("schema_version") is not None):
        raise ValueError("Expected a v0.3 manifest with metadata and figures")
    revision = convert_revision(metadata, manifest_digest)
    article_license = metadata.get("license_url") or metadata.get("license_code")
    xml_caption_sources = {"PMC_AWS", "PMC_AWS_2026", "Local_JATS"}
    figures, assets, rights, attachments = [], [], [], []
    for number, row in enumerate(raw.get("attachments") or [], 1):
        attachments.append(AttachmentRecord(
            attachment_id=row.get("attachment_id") or stable_id("attachment", revision.revision_id, number),
            revision_id=revision.revision_id, original_filename=row.get("original_filename"),
            format=row.get("format"), source_url=row.get("source_url"), relation=row.get("relation"),
            file_size=row.get("file_size"), sha256=row.get("sha256"), license_ref=row.get("license_ref"),
            access_basis=row.get("access_basis"), extraction_status=row.get("extraction_status") or "unknown",
        ))

    parents = defaultdict(list)
    for number, row in enumerate(raw["figures"], 1):
        if not row.get("panel_id"):
            parents[row.get("id")].append((number, row.get("category")))

    def add(row: dict, number: int, images: list[dict], group: str) -> None:
        category = row.get("category")
        if category not in CATEGORIES:
            category = "unclassified"
        figure_id = stable_id("figure", revision.revision_id, manifest_digest, group, number)
        label = row.get("label")
        parent_id = None
        if row.get("panel_id") and group == "figures":
            matches = [i for i, cat in parents.get(row.get("parent_id") or row.get("group_id"), [])
                       if cat == category]
            if len(matches) == 1:
                parent_id = stable_id("figure", revision.revision_id, manifest_digest, group, matches[0])
        figures.append(FigureRecord(
            figure_id=figure_id, revision_id=revision.revision_id, category=category,
            role=row.get("role"), source_label=label, canonical_label=canonical_label(category, label),
            group_id=row.get("group_id") or None, panel_id=row.get("panel_id"), ordinal=number,
            caption=row.get("caption") or None, attribution=row.get("attribution") or None,
            caption_source=row.get("caption_source") or (
                "xml" if (metadata.get("source") in xml_caption_sources and row.get("caption")
                          and row.get("label_source") in VERIFIED_LABEL_SOURCES) else None),
            source_locator=row.get("locator"), evidence_url=row.get("evidence_url"),
            detection_status=row.get("status") or "unknown", attachment_id=row.get("attachment_id"),
            parent_figure_id=parent_id, source_figure_id=row.get("id") or None,
            label_source=row.get("label_source") or "legacy_manifest",
        ))
        rights.append(RightsDecision(
            figure_id=figure_id, article_license=article_license,
            asset_license=row.get("asset_license"), credit_line=row.get("attribution") or None,
            third_party=row.get("third_party") if isinstance(row.get("third_party"), bool) else None,
            decision_reason="Legacy metadata retained without inferring use permissions",
        ))
        for index, item in enumerate(images, 1):
            assets.append(convert_asset(figure_id, index, item, default_status=row.get("status") or "unknown"))

    for number, row in enumerate(raw["figures"], 1):
        add(row, number, row.get("images") or [], "figures")

    # Current collector archives the same GA in figures and in its richer GA report.
    # Prefer the report's rendition metadata when the role, exact path and digest agree.
    ga_figures = {figure.figure_id: figure for figure in figures if figure.category == "graphical_abstract"}
    by_content = defaultdict(list)
    for number, asset in enumerate(assets):
        if asset.figure_id in ga_figures and asset.file_path and asset.sha256:
            key = (asset.file_path, asset.sha256.lower(), asset.edition)
            by_content[key].append(number)

    extra = defaultdict(list)
    extra_rows = {}
    for row in (raw.get("graphical_abstract") or {}).get("records", []):
        raw_asset = row.get("asset")
        item = {
            "edition": row.get("edition"), "reference": row.get("reference"),
            "status": row.get("status"), **(raw_asset or {}),
        }
        path, digest, edition = item.get("file"), item.get("sha256"), item.get("edition")
        key = path, digest.lower() if digest else None, edition if edition in EDITIONS else "unspecified"
        existing = by_content.get(key, []) if path and digest else []
        if len(existing) == 1:
            number = existing[0]
            current = assets[number]
            enriched = convert_asset(current.figure_id, 0, item)
            # Merge only populated report fields and keep the original rendition ID.
            updates = {f.name: getattr(enriched, f.name) for f in fields(enriched)
                       if f.name not in {"asset_id", "figure_id"} and getattr(enriched, f.name) is not None}
            assets[number] = replace(current, **updates)
            continue
        if len(existing) > 1:
            # The lossless legacy object retains the extra report evidence for review.
            continue
        coordinates = (row.get("id"), row.get("owner"), row.get("locator"))
        # An explicit matching owner and locator can identify format/edition variants.
        if not any(coordinates):
            coordinates = (None, None, len(extra_rows))
        extra_rows.setdefault(coordinates, row)
        extra[coordinates].append(item)
    for number, (key, row) in enumerate(extra_rows.items(), 1):
        add({**row, "category": "graphical_abstract", "role": "graphical_abstract",
             "label": "Graphical Abstract", "label_source": "explicit_ga"}, number,
            extra[key], "graphical_abstract")

    return Inventory(revision, figures, assets, attachments, rights)


def migrate_file(source: Path, output_dir: Path) -> Path:
    source = source.resolve(strict=True)
    output_dir = output_dir.resolve()
    if output_dir == source.parent:
        raise ValueError("Use a separate output directory, outside the manifest's own directory")
    content = source.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    legacy = json.loads(content.decode("utf-8-sig"))
    output = {
        **migrate(legacy, digest).to_dict(),
        "migration": {"source_filename": source.name, "source_sha256": digest},
        "legacy_manifest": legacy,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / f"inventory-{digest}.json"
    if target.exists():
        # Compare normalized JSON arrays because the in-memory model can use tuples.
        if read_json(target) != json.loads(json.dumps(output, allow_nan=False)):
            raise ValueError(f"Existing migration differs from deterministic result: {target}")
    else:
        write_json(target, output)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    try:
        print(migrate_file(args.manifest, args.output_dir))
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
