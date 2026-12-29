"""Discovered and independently expected figure inventories."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
import re

from records import (
    CATEGORIES, SCHEMA_VERSION, ArticleRevision, AssetRendition, AttachmentRecord,
    FigureRecord, RightsDecision, read_json,
)
from vor_audit import REFERENCE_KINDS, is_evidence_url, label_key, normalize_doi


def canonical_label(category: str, label: str | None) -> str | None:
    if not label or not label.strip():
        return None
    key = label_key(category, label)
    if category == "supplementary" and re.fullmatch(r"\d+[a-z]?", key):
        return f"s{key}"
    if category == "toc_graphic" and key in {"toc", "toc graphic", "table of contents graphic"}:
        return "toc graphic"
    if category == "visual_abstract" and key in {"visual abstract", "visual-abstract"}:
        return "visual abstract"
    return key or None


def pmc_revision_id(selected: str | None) -> str | None:
    if isinstance(selected, str) and re.fullmatch(r"PMC[0-9]+\.[1-9][0-9]*", selected, re.I):
        return f"pmc:{selected.upper()}"
    return None


@dataclass(slots=True)
class Inventory:
    revision: ArticleRevision
    figures: list[FigureRecord] = field(default_factory=list)
    assets: list[AssetRendition] = field(default_factory=list)
    attachments: list[AttachmentRecord] = field(default_factory=list)
    rights: list[RightsDecision] = field(default_factory=list)

    def __post_init__(self) -> None:
        figures = {figure.figure_id: figure for figure in self.figures}
        assets = {asset.asset_id: asset for asset in self.assets}
        attachments = {attachment.attachment_id: attachment for attachment in self.attachments}
        if (len(figures), len(assets), len(attachments)) != (
                len(self.figures), len(self.assets), len(self.attachments)):
            raise ValueError("Duplicate inventory ID")
        for figure in self.figures:
            if figure.revision_id != self.revision.revision_id:
                raise ValueError("Figure belongs to a different revision")
            if figure.attachment_id and figure.attachment_id not in attachments:
                raise ValueError("Unknown figure attachment")
            if figure.parent_figure_id:
                parent = figures.get(figure.parent_figure_id)
                if (parent is None or parent.category != figure.category
                        or parent.parent_figure_id or parent.panel_id):
                    raise ValueError("A panel needs a parent figure in the same category and revision")
        if any(asset.figure_id not in figures for asset in self.assets):
            raise ValueError("Unknown rendition figure")
        if any(att.revision_id != self.revision.revision_id for att in self.attachments):
            raise ValueError("Attachment belongs to a different revision")
        seen = set()
        for right in self.rights:
            key = right.figure_id, right.asset_id
            if (key in seen or right.figure_id not in figures or
                    (right.asset_id is not None and
                     (right.asset_id not in assets or assets[right.asset_id].figure_id != right.figure_id))):
                raise ValueError("Invalid or duplicate rights scope")
            seen.add(key)

    def content_groups(self) -> dict[str, list[str]]:
        """Deduplicate known bytes by hash while keeping every usage and rendition."""
        groups = defaultdict(list)
        for asset in self.assets:
            if asset.sha256 and re.fullmatch(r"[0-9a-fA-F]{64}", asset.sha256):
                groups[asset.sha256.lower()].append(asset.asset_id)
        return dict(groups)

    def to_dict(self) -> dict:
        data = asdict(self)
        for row in data["assets"]:
            if row["provenance"] is None:
                del row["provenance"]
        for row in data["attachments"]:
            if not row["extraction_errors"]:
                del row["extraction_errors"]
        return {"schema_version": SCHEMA_VERSION, **data, "content_groups": self.content_groups()}

    @classmethod
    def from_dict(cls, data: dict) -> Inventory:
        if data.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("Unsupported inventory schema version")
        return cls(
            ArticleRevision(**data["revision"]),
            [FigureRecord(**row) for row in data["figures"]],
            [AssetRendition(**row) for row in data["assets"]],
            [AttachmentRecord(**row) for row in data["attachments"]],
            [RightsDecision(**row) for row in data["rights"]],
        )


@dataclass(frozen=True, slots=True)
class ExpectedFigure:
    expected_id: str
    category: str
    label: str
    locator: str
    evidence_url: str
    caption: str | None = None
    source_figure_id: str | None = None
    source_locator: str | None = None
    group_id: str | None = None
    panel_id: str | None = None
    attachment_id: str | None = None


@dataclass(frozen=True, slots=True)
class VerificationScope:
    status: str
    locator: str
    evidence_url: str
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class ExpectedInventory:
    revision: ArticleRevision
    source: dict
    scope: dict[str, VerificationScope]
    figures: tuple[ExpectedFigure, ...]

    def __post_init__(self) -> None:
        if not normalize_doi(self.revision.doi) or self.revision.version_kind != "published":
            raise ValueError("An independent expected inventory requires a DOI and a published revision")
        if self.source.get("kind") not in REFERENCE_KINDS or not is_evidence_url(self.source.get("url")):
            raise ValueError("Expected inventory needs an independent HTTPS publisher reference")
        try:
            checked_on = self.source.get("checked_on", "")
            if date.fromisoformat(checked_on).isoformat() != checked_on:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("Expected inventory needs a check date in YYYY-MM-DD") from None
        if not self.scope:
            raise ValueError("Declare the scope of verification")
        for category, scope in self.scope.items():
            if (category not in CATEGORIES or
                scope.status not in {"complete", "partial", "confirmed_not_provided"} or
                not scope.locator.strip() or not is_evidence_url(scope.evidence_url)):
                raise ValueError("Invalid verification scope")
            if scope.status == "confirmed_not_provided" and (
                    not self.revision.version_verified or not scope.reason or not scope.reason.strip()):
                raise ValueError("Confirmed absence needs a verified revision and explicit evidence")
        seen = set()
        for figure in self.figures:
            scope = self.scope.get(figure.category)
            if (not scope or scope.status == "confirmed_not_provided" or
                    not figure.locator.strip() or not is_evidence_url(figure.evidence_url) or
                    not canonical_label(figure.category, figure.label) or
                    not figure.expected_id or figure.expected_id in seen):
                raise ValueError("Invalid or duplicate expected figure")
            seen.add(figure.expected_id)
        for category, scope in self.scope.items():
            if scope.status == "complete" and not any(row.category == category for row in self.figures):
                raise ValueError("Use confirmed_not_provided for an explicitly verified empty category")


def read_expected_index(path: Path) -> dict[tuple[str, str], ExpectedInventory]:
    raw = read_json(path)
    if raw.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Use the versioned expected inventory for Phase 2A audit")
    if not isinstance(raw.get("articles"), list) or not raw["articles"]:
        raise ValueError("Expected a non-empty articles list")
    result = {}
    for row in raw["articles"]:
        revision = ArticleRevision(**row["revision"])
        doi = normalize_doi(revision.doi)
        if doi != normalize_doi(row.get("doi")):
            raise ValueError("Index and revision DOI disagree")
        scope = {key: VerificationScope(**value) for key, value in row["scope"].items()}
        figures = []
        for figure in row["figures"]:
            if "evidence_url" not in figure:
                figure = {**figure, "evidence_url": row["source"]["url"]}
            figures.append(ExpectedFigure(**figure))
        key = doi, revision.revision_id
        if key in result:
            raise ValueError("Duplicate expected revision")
        result[key] = ExpectedInventory(revision, row["source"], scope, tuple(figures))
    return result
