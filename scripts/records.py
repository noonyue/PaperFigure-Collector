"""Portable Phase 2A records. Missing evidence is represented by null."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile

SCHEMA_VERSION = "0.4.0"
CATEGORIES = (
    "graphical_abstract", "toc_graphic", "visual_abstract", "main",
    "extended_data", "supplementary", "unclassified",
)
VERSION_KINDS = ("published", "author_manuscript", "reviewed_preprint", "unknown")
EDITIONS = ("web_only", "print_only", "unspecified")
USES = tuple("ABCDEFG")
PERMISSIONS = ("allowed", "restricted", "prohibited", "unknown")
AUDIT_STATUSES = (
    "matched", "missing_record", "missing_asset", "ambiguous", "extra_record",
    "caption_mismatch", "version_mismatch", "needs_review", "not_checked",
)
COUNT_FIELDS = (
    "expected_count", "matched_count", "verified_asset_count", "missing_count",
    "extra_count", "ambiguous_count", "caption_mismatch_count", "version_mismatch_count",
    "rights_unknown_count",
)


def stable_id(prefix: str, *identity: object) -> str:
    encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return f"{prefix}:{hashlib.sha256(encoded).hexdigest()}"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def write_json(path: Path, data: dict) -> None:
    """Publish a fully written JSON document in one filesystem operation."""
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if "temporary" in locals():
            temporary.unlink(missing_ok=True)


@dataclass(frozen=True, slots=True)
class ArticleRevision:
    revision_id: str
    version_kind: str = "unknown"
    doi: str | None = None
    pmid: str | None = None
    pmcid: str | None = None
    publisher: str | None = None
    journal: str | None = None
    publication_date: str | None = None
    source_id: str | None = None
    source_url: str | None = None
    xml_sha256: str | None = None
    pdf_sha256: str | None = None
    observed_at: str | None = None
    source_version: str | None = None
    version_verified: bool = False

    def __post_init__(self) -> None:
        if not self.revision_id or self.version_kind not in VERSION_KINDS:
            raise ValueError("A revision needs an identifier and a supported version kind")
        if self.version_verified and self.version_kind == "unknown":
            raise ValueError("An unknown version cannot be verified")


@dataclass(frozen=True, slots=True)
class FigureRecord:
    figure_id: str
    revision_id: str
    category: str
    role: str | None = None
    source_label: str | None = None
    canonical_label: str | None = None
    group_id: str | None = None
    panel_id: str | None = None
    ordinal: int | None = None
    caption: str | None = None
    caption_source: str | None = None
    attribution: str | None = None
    source_locator: str | None = None
    evidence_url: str | None = None
    detection_status: str = "unknown"
    attachment_id: str | None = None
    parent_figure_id: str | None = None
    source_figure_id: str | None = None
    label_source: str | None = None

    def __post_init__(self) -> None:
        if not self.figure_id or not self.revision_id or self.category not in CATEGORIES:
            raise ValueError("A figure needs its own ID, revision and supported category")
        if self.parent_figure_id == self.figure_id:
            raise ValueError("A figure cannot be its own parent")


@dataclass(frozen=True, slots=True)
class AssetRendition:
    asset_id: str
    figure_id: str
    source_reference: str | None = None
    source_url: str | None = None
    format: str | None = None
    width: int | float | None = None
    height: int | float | None = None
    dimension_unit: str | None = None
    dpi: int | float | None = None
    edition: str = "unspecified"
    quality_claim: str | None = None
    quality_evidence: str | None = None
    file_path: str | None = None
    file_size: int | None = None
    sha256: str | None = None
    downloaded_at: str | None = None
    status: str = "unknown"
    source_version: str | None = None
    source_version_id: str | None = None
    source_doi: str | None = None
    acquisition_method: str | None = None
    legacy_asset_license: str | None = None
    provenance: dict | None = None

    def __post_init__(self) -> None:
        if not self.asset_id or not self.figure_id or self.edition not in EDITIONS:
            raise ValueError("A rendition needs its own ID, figure and supported edition")


@dataclass(frozen=True, slots=True)
class AttachmentRecord:
    attachment_id: str
    revision_id: str
    original_filename: str | None = None
    format: str | None = None
    source_url: str | None = None
    relation: str | None = None
    file_size: int | None = None
    sha256: str | None = None
    license_ref: str | None = None
    access_basis: str | None = None
    extraction_status: str = "unknown"
    extraction_errors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RightsDecision:
    figure_id: str
    asset_id: str | None = None
    permissions: dict[str, str] = field(default_factory=lambda: dict.fromkeys(USES, "unknown"))
    article_license: str | None = None
    asset_license: str | None = None
    license_version: str | None = None
    copyright_holder: str | None = None
    credit_line: str | None = None
    third_party: bool | None = None
    access_basis: str | None = None
    contract_scope: str | None = None
    retention: str | None = None
    evidence_url: str | None = None
    observed_at: str | None = None
    restrictions: tuple[str, ...] = ()
    decision_reason: str | None = None

    def __post_init__(self) -> None:
        if not self.figure_id or self.permissions.keys() != set(USES):
            raise ValueError("Rights must be scoped to a figure and record all actions A–G")
        if any(permission not in PERMISSIONS for permission in self.permissions.values()):
            raise ValueError("Unsupported rights decision")


@dataclass(frozen=True, slots=True)
class AuditResult:
    doi: str | None
    revision_id: str
    observed_revision_id: str
    status: str
    counts: dict[str, int]
    categories: dict[str, dict]
    rows: list[dict]
    source: dict
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict:
        return asdict(self)
