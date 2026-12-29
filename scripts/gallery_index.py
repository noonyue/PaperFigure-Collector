"""Index archive relationships, verify media, and summarize a local gallery."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
import re

from gallery_data import INPUT_ERRORS, GalleryInput, doi_link, read_source, safe_url
from gallery_preview import PreviewCache
from records import CATEGORIES, RightsDecision, USES, stable_id
from rights import permits
from vor_audit import normalize_doi

STATUSES = {"downloaded", "detected_not_accessible", "candidate_needs_review",
            "not_found_in_source", "confirmed_not_provided", "unknown", "partial", "missing"}


def status(value: str | None) -> str:
    if not isinstance(value, str):
        return "unknown"
    return value if value in STATUSES else {
        "needs_review": "candidate_needs_review", "failed": "missing",
        "not_downloaded": "missing", "unavailable": "detected_not_accessible",
        "missing_file": "missing", "n/a": "unknown",
    }.get(value, "unknown")


def audit_status(value: str | None) -> str:
    if value in {"matched", "not_checked", "confirmed_not_provided"}:
        return value
    if value in {"missing_record", "missing_asset", "asset_unavailable", "incomplete"}:
        return "incomplete"
    return "needs_review" if value else "not_checked"


def article_key(source: GalleryInput) -> tuple:
    rev = source.inventory.revision
    return (normalize_doi(rev.doi) or rev.pmcid or str(source.path),
            rev.revision_id, rev.version_kind)


def rights_view(decision: RightsDecision | None, article_license: str | None) -> dict:
    rights = asdict(decision) if decision else {"permissions": dict.fromkeys(USES, "unknown")}
    rights["article_license"] = rights.get("article_license") or article_license
    rights["evidence_url"] = safe_url(rights.get("evidence_url"))
    rights["permissions_unknown"] = "unknown" in rights["permissions"].values()
    rights["internal_display_allowed"] = permits(decision, "E")
    rights["public_export_enabled"] = permits(decision, "F")
    return rights


def findings_for(article: dict, report: dict) -> list[dict]:
    revision = article["revision"]
    if report.get("doi") and normalize_doi(report["doi"]) != normalize_doi(revision["doi"]):
        return []
    if report.get("revision_id") and report["revision_id"] != revision["revision_id"]:
        return []
    if report.get("observed_revision_id") and report["observed_revision_id"] != revision["revision_id"]:
        return []
    observed = (report.get("source") or {}).get("observed_revision") or {}
    if observed.get("version_kind") and observed["version_kind"] != revision["version_kind"]:
        return []
    rows = report.get("rows") or report.get("figures") or []
    return [{
        "status": audit_status(row.get("status")), "original_status": row.get("status"),
        "category": row.get("category") or (row.get("expected") or {}).get("category"),
        "label": (row.get("expected") or {}).get("label") or row.get("label"),
        "locator": (row.get("expected") or {}).get("locator") or row.get("locator"),
        "caption": (row.get("expected") or {}).get("caption"),
        "evidence_url": safe_url((row.get("expected") or {}).get("evidence_url")
                                 or (report.get("source") or {}).get("url")
                                 or (report.get("reference") or {}).get("url")),
        "figure_ids": [item.get("figure_id") for item in row.get("discovered", [])],
        "source_ids": [item.get("id") for item in row.get("source_records", [])],
        "issues": row.get("issues") or [],
    } for row in rows]


def figure_findings(record: dict, findings: list[dict]) -> list[dict]:
    return [row for row in findings if row["category"] == record["category"] and (
        record["figure_id"] in row["figure_ids"] or
        (record["source_figure_id"] and record["source_figure_id"] in row["source_ids"])
    )]


def version_view(source: GalleryInput) -> dict:
    rev, md = source.inventory.revision, source.metadata
    date_year = re.match(r"^[0-9]{4}(?![0-9])", rev.publication_date or "")
    recorded_year = str(md.get("publication_year") or md.get("year") or "")
    return {
        "key": stable_id("article", *article_key(source)), "revision": asdict(rev),
        "title": md.get("title"), "abstract": md.get("abstract"), "authors": md.get("authors") or md.get("author_list"),
        "bilingual": md.get("bilingual") or {},
        "journal": rev.journal or md.get("journal"),
        "year": date_year[0] if date_year else recorded_year if re.fullmatch(r"[0-9]{4}", recorded_year) else None,
        "article_license": md.get("license_url") or md.get("license_code") or md.get("article_license"),
        "doi_url": doi_link(rev.doi), "ga_status": status(source.ga.get("status")),
        "ga_reason": source.ga.get("reason"), "ga_evidence": safe_url(source.ga.get("absence_evidence_url")),
        "collection_status": md.get("collection_status"), "collection_reason": md.get("collection_reason"),
        "figures": [], "findings": [], "audit_status": "not_checked", "input_names": [],
    }


def attach(source: GalleryInput, article: dict, cache: PreviewCache) -> list[dict]:
    inv = source.inventory
    by_figure = defaultdict(list)
    rights = {(item.figure_id, item.asset_id): item for item in inv.rights}
    attachments = {item.attachment_id: asdict(item) for item in inv.attachments}
    for asset in inv.assets:
        decision = rights.get((asset.figure_id, asset.asset_id)) or rights.get((asset.figure_id, None))
        rw = rights_view(decision, article["article_license"])
        blocked = any(rw["permissions"][use] in {"restricted", "prohibited"} for use in ("C", "E"))
        media = cache.prepare(asset, source.root, blocked=blocked)
        source_record = asdict(asset)
        source_record["source_url"] = safe_url(asset.source_url)
        name = PureWindowsPath(asset.file_path).name if asset.file_path else None
        by_figure[asset.figure_id].append({
            "key": stable_id("use", article["key"], asset.figure_id, asset.asset_id),
            "record": source_record, "name": name, "rights": rw, **media,
            "status": ("downloaded" if media["verified"] else "missing"
                       if media["reason"] in {"missing_file", "sha256_unverified", "unsafe_or_unreadable_path"}
                       else "detected_not_accessible" if blocked
                       else "missing" if asset.status == "downloaded" else status(asset.status)),
        })
    output = []
    for fig in inv.figures:
        contents = by_figure[fig.figure_id]
        own_rights = rights_view(rights.get((fig.figure_id, None)), article["article_license"])
        record = asdict(fig)
        record["evidence_url"] = safe_url(fig.evidence_url)
        attachment = attachments.get(fig.attachment_id)
        if attachment:
            attachment["source_url"] = safe_url(attachment["source_url"])
        output.append({
            "record": record, "assets": contents, "attachment": attachment, "rights": own_rights,
            "status": ("partial" if any(a["verified"] for a in contents) and any(not a["verified"] for a in contents)
                       else "downloaded" if any(a["verified"] for a in contents)
                       else "missing" if any(a["status"] == "missing" for a in contents)
                       else "detected_not_accessible" if any(a["status"] == "detected_not_accessible" for a in contents)
                       else "missing" if fig.detection_status == "downloaded" else status(fig.detection_status)),
        })
    return output


def summarize(articles: list[dict], errors: list[dict], inputs: int) -> dict:
    figs = [fig for item in articles for fig in item["figures"]]
    assets = [asset for fig in figs for asset in fig["assets"]]
    top = list({(a["key"], f["presentation_key"]): f for a in articles for f in a["figures"]
                if not (f["record"]["panel_id"] and f["record"]["parent_figure_id"])}.values())
    count = Counter(item["record"]["category"] for item in top)
    return {
        "inputs": inputs, "papers": len({normalize_doi(a["revision"]["doi"])
                  or a["revision"]["pmcid"] or a["key"] for a in articles}),
        "versions": len(articles), "figures": len(top), "figure_records": len(figs),
        "categories": {category: count[category] for category in CATEGORIES},
        "assets": len(assets), "downloaded": sum(a["verified"] for a in assets),
        "unique_files": len({a["original"] for a in assets if a["verified"]}),
        "unpreviewable": sum(not a["preview"] for a in assets),
        "unknown_rights": sum(a["rights"]["permissions_unknown"] for a in assets),
        "review": sum(f["status"] == "candidate_needs_review" or f["audit_status"] == "needs_review"
                      or f["record"]["detection_status"] in {"candidate_needs_review", "needs_review"} for f in top)
                  + sum(a["ga_status"] == "candidate_needs_review" and not any(
                        f["record"]["category"] == "graphical_abstract" and
                        f["record"]["detection_status"] in {"candidate_needs_review", "needs_review"}
                        for f in a["figures"]) for a in articles),
        "unverified_versions": sum(not a["revision"]["version_verified"] for a in articles),
        "missing_files": sum(a["status"] == "missing" for a in assets),
        "unmatched_figures": sum(row["status"] == "incomplete" for a in articles for row in a["findings"]),
        "input_errors": len(errors),
    }


def build_index(sources: list[tuple[Path, Path | None]], output: Path, title: str,
                audit_entries: list[dict] = ()) -> dict:
    cache = PreviewCache(output)
    grouped = defaultdict(list)
    errors = []
    for path, root in sources:
        try:
            source = read_source(path, root)
            grouped[article_key(source)].append(source)
        except INPUT_ERRORS as error:
            errors.append({"input": path.name, "error": str(error)})
    articles = []
    for entries in grouped.values():
        # Legacy/supplied bibliographic metadata can enrich an identical DOI and revision.
        entries.sort(key=lambda row: (not bool(row.metadata.get("title")), str(row.path)))
        article = version_view(entries[0])
        records = {}
        reports = []
        local_issues = []
        for source in entries:
            try:
                prepared = attach(source, article, cache)
            except INPUT_ERRORS as error:
                errors.append({"input": source.path.name, "error": str(error)})
                continue
            for item in prepared:
                fig = item["record"]["figure_id"]
                if fig not in records:
                    records[fig] = item
                    continue
                existing = records[fig]
                if existing["record"] != item["record"]:
                    local_issues.append({"input": source.path.name, "error": f"Conflicting figure record {fig}"})
                    continue
                by_asset = {a["key"]: a for a in existing["assets"]}
                for asset in item["assets"]:
                    old_asset = by_asset.get(asset["key"])
                    if old_asset is None:
                        by_asset[asset["key"]] = asset
                    elif old_asset["record"] != asset["record"] or old_asset["rights"] != asset["rights"]:
                        local_issues.append({"input": source.path.name, "error": f"Conflicting rendition {asset['key']}"})
                    elif asset["verified"] and not old_asset["verified"]:
                        by_asset[asset["key"]] = asset
                existing["assets"] = list(by_asset.values())
                if any(a["verified"] for a in existing["assets"]):
                    existing["status"] = "downloaded" if all(
                        a["verified"] for a in existing["assets"]) else "partial"
            if source.ga and article["ga_status"] == "unknown":
                article.update(ga_status=status(source.ga.get("status")), ga_reason=source.ga.get("reason"),
                               ga_evidence=safe_url(source.ga.get("absence_evidence_url")))
            if source.audit:
                reports.append(source.audit)
            article["input_names"].append(source.path.name)
        errors.extend(local_issues)
        if not article["input_names"]:
            continue
        explicit = [report for report in audit_entries if report.get("revision_id") and
                    report.get("revision_id") == article["revision"]["revision_id"] and
                    normalize_doi(report.get("doi")) == normalize_doi(article["revision"]["doi"])]
        selected = explicit or reports
        for report in selected:
            try:
                for finding in findings_for(article, report):
                    if finding not in article["findings"]:
                        article["findings"].append(finding)
            except INPUT_ERRORS as error:
                errors.append({"input": str(article["revision"]["doi"] or article["key"]), "error": str(error)})
        if article["findings"]:
            statuses = {row["status"] for row in article["findings"]}
            article["audit_status"] = next((s for s in ("incomplete", "needs_review", "matched") if s in statuses),
                                           "not_checked")
        article["figures"] = list(records.values())
        for item in article["figures"]:
            record = item["record"]
            item["presentation_key"] = record["figure_id"]
            if (record["category"] == "unclassified" and record["attachment_id"] and not record["source_label"]
                    and len(item["assets"]) == 1 and item["assets"][0]["verified"]):
                media = item["assets"][0]["record"]
                item["presentation_key"] = stable_id("positions", record["attachment_id"],
                                                    media["acquisition_method"], media["sha256"].lower())
            item["findings"] = figure_findings(item["record"], article["findings"])
            flags = {row["status"] for row in item["findings"]}
            item["audit_status"] = next((s for s in ("incomplete", "needs_review", "matched") if s in flags),
                                        "not_checked")
        if article["ga_status"] == "unknown" and any(
                f["record"]["category"] == "graphical_abstract" and f["status"] == "downloaded"
                for f in article["figures"]):
            article["ga_status"] = "downloaded"
        articles.append(article)
    return {
        "gallery_schema_version": "1.0",
        "title": title, "generated_at": datetime.now(timezone.utc).isoformat(),
        "articles": articles, "errors": errors, "stats": summarize(articles, errors, len(sources)),
    }
