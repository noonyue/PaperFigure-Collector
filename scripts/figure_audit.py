#!/usr/bin/env python3
"""Compare an independent publication index with a discovered inventory and local bytes."""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path, PureWindowsPath

from inventory import (
    ExpectedFigure, ExpectedInventory, Inventory, canonical_label, pmc_revision_id, read_expected_index,
)
from records import COUNT_FIELDS, CATEGORIES, AssetRendition, AuditResult, FigureRecord, file_sha256, read_json, write_json
from vor_audit import SHA256_RE, normalize_doi


def check_file(asset: AssetRendition, root: Path) -> dict:
    result = {
        "asset_id": asset.asset_id, "file_path": asset.file_path,
        "expected_sha256": asset.sha256, "actual_sha256": None,
        "edition": asset.edition, "source_url": asset.source_url,
        "acquisition_method": asset.acquisition_method, "status": "unavailable",
    }
    if asset.status != "downloaded" or not asset.file_path:
        return result
    relative = Path(asset.file_path)
    windows = PureWindowsPath(asset.file_path)
    if relative.is_absolute() or windows.anchor or ":" in asset.file_path or ".." in windows.parts + relative.parts:
        return {**result, "status": "invalid_path"}
    try:
        path = (root / relative).resolve()
        if not path.is_relative_to(root):
            return {**result, "status": "invalid_path"}
        if not path.is_file():
            return {**result, "status": "missing_file"}
        digest = file_sha256(path)
        result["actual_sha256"] = digest
        if not asset.sha256 or not SHA256_RE.fullmatch(asset.sha256):
            return {**result, "status": "missing_hash"}
        if digest != asset.sha256.lower():
            return {**result, "status": "hash_mismatch"}
        if asset.file_size is not None and path.stat().st_size != asset.file_size:
            return {**result, "status": "size_mismatch"}
        return {**result, "status": "verified"}
    except (OSError, RuntimeError, ValueError):
        return {**result, "status": "unreadable_file"}


def figure_candidates(expected: ExpectedFigure, records: list[FigureRecord]) -> tuple[list[FigureRecord], bool]:
    label = canonical_label(expected.category, expected.label)
    seen = []
    for figure in records:
        if figure.category != expected.category or figure.panel_id != expected.panel_id:
            continue
        identity = (
            (expected.source_figure_id, figure.source_figure_id),
            (expected.source_locator, figure.source_locator),
            (expected.group_id, figure.group_id),
            (expected.attachment_id, figure.attachment_id),
        )
        found_label = figure.canonical_label or canonical_label(figure.category, figure.source_label)
        exact = sum(1 for left, right in identity if left and left == right)
        conflict = any(left and right and left != right for left, right in identity)
        if found_label == label or exact:
            reliable_label = figure.label_source not in {
                "file_name", "filename", "generated", "legacy_manifest", "fallback", "asset", "inferred",
            }
            rank = (found_label == label and not conflict, not conflict, exact)
            conflict = bool(conflict or (found_label and found_label != label)
                            or (not reliable_label and not exact))
            seen.append((rank, figure, conflict))
    if not seen:
        return [], False
    best = max(rank for rank, _, _ in seen)
    finalists = [(figure, conflict) for rank, figure, conflict in seen if rank == best]
    return [figure for figure, _ in finalists], any(conflict for _, conflict in finalists)


def count_rows(rows: list[dict]) -> dict[str, int]:
    counts = Counter(row["status"] for row in rows)
    return dict(zip(COUNT_FIELDS, (
        sum(row["expected"] is not None for row in rows),
        sum(row["matched_identity"] for row in rows),
        len({asset["asset_id"] for row in rows for asset in row["assets"]
             if asset["status"] == "verified"}),
        sum(row["status"] == "missing_record" or "missing_asset" in row["issues"] for row in rows),
        counts["extra_record"], counts["ambiguous"],
        sum("caption_mismatch" in row["issues"] for row in rows),
        counts["version_mismatch"], sum(row["rights_unknown"] for row in rows),
    )))


def audit(expected: ExpectedInventory, inventory: Inventory, asset_root: Path) -> AuditResult:
    asset_root = asset_root.resolve(strict=True)
    if not asset_root.is_dir():
        raise ValueError("Asset root must be a directory")
    revision, observed = expected.revision, inventory.revision
    doi = normalize_doi(revision.doi)
    outcome = None
    different_doi = normalize_doi(observed.doi) != doi
    if (observed.version_kind not in {"unknown", revision.version_kind} or
            (different_doi and normalize_doi(observed.doi)) or
            (revision.version_verified and observed.version_verified and
             revision.revision_id != observed.revision_id)):
        outcome = "version_mismatch"
    elif different_doi or not (revision.version_verified and observed.version_verified):
        outcome = "needs_review"

    rows = []
    candidates = [figure_candidates(row, inventory.figures) if outcome is None else ([], False)
                  for row in expected.figures]
    demands = Counter(figure.figure_id for options, _ in candidates if len(options) == 1 for figure in options)
    assets = defaultdict(list)
    for asset in inventory.assets:
        assets[asset.figure_id].append(asset)
    decisions = {(right.figure_id, right.asset_id): right for right in inventory.rights}

    def has_unknown_rights(figure_id: str) -> bool:
        relevant = [decisions.get((figure_id, asset.asset_id)) or decisions.get((figure_id, None))
                    for asset in assets[figure_id]] or [decisions.get((figure_id, None))]
        return any(right is None or "unknown" in right.permissions.values() for right in relevant)

    def append(category: str, status: str, *, item: ExpectedFigure | None = None,
               options: tuple[FigureRecord, ...] | list[FigureRecord] = (),
               matched_identity: bool = False, checks: tuple | list = (), issues: tuple | list = (),
               rights_unknown: bool = False) -> None:
        rows.append({
            "category": category, "status": status, "expected": asdict(item) if item else None,
            "discovered": [asdict(figure) for figure in options], "matched_identity": matched_identity,
            "assets": list(checks), "issues": list(issues), "rights_unknown": rights_unknown,
        })

    known = set()
    for item, (options, conflict) in zip(expected.figures, candidates):
        known.update(figure.figure_id for figure in options)
        if outcome or not options:
            append(item.category, outcome or "missing_record", item=item)
            continue
        if len(options) > 1 or demands[options[0].figure_id] > 1:
            append(item.category, "ambiguous", item=item, options=options)
            continue
        if conflict:
            append(item.category, "needs_review", item=item, options=options)
            continue
        figure = options[0]
        checks = []
        for asset in assets[figure.figure_id]:
            asset_revision = pmc_revision_id(asset.source_version_id)
            asset_doi = normalize_doi(asset.source_doi)
            if ((asset_doi and asset_doi != doi) or
                    (asset_revision and revision.revision_id.startswith("pmc:") and
                     asset_revision != revision.revision_id) or
                    asset.source_version in {"author_manuscript", "reviewed_preprint"}):
                checks.append({"asset_id": asset.asset_id, "status": "version_mismatch",
                               "source_version_id": asset.source_version_id, "source_doi": asset.source_doi,
                               "file_path": asset.file_path})
            else:
                checks.append(check_file(asset, asset_root))
        issues = []
        if item.caption and figure.caption and " ".join(item.caption.split()) != " ".join(figure.caption.split()):
            issues.append("caption_mismatch")
        elif item.caption and not figure.caption:
            issues.append("needs_review")
        if not checks or not any(check["status"] == "verified" for check in checks):
            issues.append("missing_asset")
        if any(check["status"] in {"hash_mismatch", "size_mismatch", "invalid_path", "version_mismatch",
                                    "missing_hash", "unreadable_file", "missing_file"}
               for check in checks):
            issues.append("needs_review")
        if any(check["status"] == "version_mismatch" for check in checks):
            issues.insert(0, "version_mismatch")
        if checks and all(check.get("acquisition_method") == "pdf_crop" for check in checks):
            if "needs_review" not in issues:
                issues.append("needs_review")
        append(item.category, issues[0] if issues else "matched", item=item, options=options,
               matched_identity=True, checks=checks, issues=issues, rights_unknown=has_unknown_rights(figure.figure_id))

    figures_by_id = {figure.figure_id: figure for figure in inventory.figures}
    for figure in inventory.figures:
        if figure.figure_id in known:
            continue
        scope = expected.scope.get(figure.category)
        parent = figures_by_id.get(figure.parent_figure_id)
        parent_only = parent is not None and parent.figure_id in known and not any(
            item.category == parent.category and item.panel_id and (
                (item.group_id and item.group_id == figure.group_id) or
                canonical_label(item.category, item.label) ==
                f"{parent.canonical_label or canonical_label(parent.category, parent.source_label)}{item.panel_id.casefold()}"
            ) for item in expected.figures
        )
        checked = scope and scope.status in {"complete", "confirmed_not_provided"} and not parent_only
        status = outcome if outcome and checked else "extra_record" if checked else "not_checked"
        # Version mismatches are counted per expected entry, with one scope-level row for empty scopes.
        if outcome == "version_mismatch" and checked:
            status = "not_checked"
        append(figure.category, status, options=(figure,),
               rights_unknown=status == "extra_record" and has_unknown_rights(figure.figure_id))

    categories = {}
    for category in CATEGORIES:
        scope = expected.scope.get(category)
        subset = [row for row in rows if row["category"] == category]
        if scope and outcome and not any(row["expected"] is not None for row in subset):
            append(category, outcome)
            subset = [row for row in rows if row["category"] == category]
        if scope is None:
            status = "not_checked"
        elif outcome:
            status = outcome
        elif any(row["status"] not in {"matched", "not_checked"} for row in subset) or scope.status == "partial":
            status = "needs_review"
        else:
            status = "confirmed_not_provided" if scope.status == "confirmed_not_provided" else "matched"
        categories[category] = {"status": status, "scope": asdict(scope) if scope else None, **count_rows(subset)}

    status = outcome or ("needs_review" if any(
        cat["status"] == "needs_review" for cat in categories.values()) else "matched")
    return AuditResult(doi, revision.revision_id, observed.revision_id, status,
                       count_rows(rows), categories, rows, {
                           **expected.source, "expected_revision": asdict(revision),
                           "observed_revision": asdict(observed),
                       })


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", required=True, type=Path)
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--asset-root", required=True, type=Path)
    parser.add_argument("--expected-revision", help="Select an independently checked revision")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        inventory = Inventory.from_dict(read_json(args.inventory))
        index = read_expected_index(args.index)
        doi = normalize_doi(inventory.revision.doi)
        revision = args.expected_revision or inventory.revision.revision_id
        expected = index.get((doi, revision))
        if expected is None and args.expected_revision is None:
            alternatives = [entry for (key, _), entry in index.items() if doi == key]
            if len(alternatives) == 1:
                expected = alternatives[0]
        if expected is None:
            raise ValueError("Specify an expected revision listed for this DOI")
        report = audit(expected, inventory, args.asset_root).to_dict()
        if args.output:
            if args.output.exists():
                raise ValueError("Audit output already exists. Choose a new path.")
            write_json(args.output, report)
        else:
            print(json.dumps(report, ensure_ascii=True, indent=2))
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
