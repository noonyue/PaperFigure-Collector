"""Archive explicitly linked publisher HTML renditions as Phase 2A inventories."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import re

from PIL import Image

from html_springer import normalize_input, parse_article, parse_detail
from html_transport import HtmlTransport, HtmlAccessError, Fetched
from inventory import Inventory, canonical_label
from records import (
    ArticleRevision,
    FigureRecord,
    AssetRendition,
    RightsDecision,
    stable_id,
    write_json,
)

THIRD_PARTY = re.compile(
    r"(?:reproduced|adapted).{0,90}(?:permission|copyright)|"
    r"copyright|©|all rights reserved|"
    r"created (?:in|with) BioRender|not (?:included|covered).{0,45}Creative Commons",
    re.I,
)
IMAGE_FORMATS = {
    "PNG": ".png",
    "JPEG": ".jpg",
    "TIFF": ".tiff",
    "WEBP": ".webp",
    "GIF": ".gif",
}
GA_REASON = "No explicitly labelled graphical abstract was found; social images remain review candidates."


def now():
    return datetime.now(timezone.utc).isoformat()


def local_archive_basis(article, figure):
    # Local saving of unchanged licensed content is separate from F/G redistribution rights.
    if not article.license_url:
        return None, "license_unknown_link_only"
    if not figure.caption:
        return None, "caption_not_available_rights_unreviewed"
    if THIRD_PARTY.search(" ".join([figure.caption or "", figure.credit_line or ""])):
        return None, "third_party_rights_need_review"
    return "article_cc_license_unchanged_local_research", None


def image_info(raw):
    with Image.open(BytesIO(raw), formats=list(IMAGE_FORMATS)) as image:
        if image.width * image.height > 40_000_000:
            raise ValueError("image_pixel_limit")
        image.load()
        if image.format not in IMAGE_FORMATS:
            raise ValueError("unsupported_image_format")
        return image.format, image.width, image.height


def collect_html(
    identifier,
    output: Path,
    *,
    transport=None,
    article_snapshot=None,
    snapshot_receipt=None,
) -> tuple[Path, dict]:
    """HTML-only acquisition. Never imports or invokes a PDF downloader."""
    doi, url = normalize_input(identifier)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    manifest = output / "html.inventory.json"
    if manifest.exists():
        raise ValueError("choose_a_new_html_collection_directory")
    transport = transport or HtmlTransport(output / "evidence")
    try:
        if article_snapshot is None:
            page = transport.get(url, "article")
        else:
            receipt = json.loads(Path(snapshot_receipt).read_text(encoding="utf8"))
            if Path(article_snapshot).stat().st_size > 8 * 1024 * 1024:
                raise ValueError("snapshot_size_limit")
            raw = Path(article_snapshot).read_bytes()
            if (
                receipt.get("status") != 200
                or not receipt.get("observed_at")
                or receipt.get("sha256") != sha256(raw).hexdigest()
                or normalize_input(receipt.get("final_url", ""))[0] != doi
            ):
                raise ValueError("snapshot_receipt_mismatch")
            page = Fetched(raw, url, "text/html", sha256(raw).hexdigest())
            evidence = output / "evidence"
            evidence.mkdir(exist_ok=True)
            (evidence / (page.sha256 + ".html")).write_bytes(raw)
            transport.events.append(
                {
                    "url": url,
                    "kind": "verified_local_html_snapshot",
                    "sha256": page.sha256,
                    "original_observed_at": receipt.get("observed_at"),
                    "receipt_sha256": sha256(
                        Path(snapshot_receipt).read_bytes()
                    ).hexdigest(),
                }
            )
        article = parse_article(page.data, page.url, doi)
    except (HtmlAccessError, ValueError) as error:
        code = error.code if isinstance(error, HtmlAccessError) else str(error)
        revision = ArticleRevision(
            stable_id("html_revision", doi, "unavailable"),
            "unknown",
            doi,
            source_url=url,
            source_version="publisher_web_unavailable",
            observed_at=now(),
        )
        inv = Inventory(revision)
        counts = {
            "discovery_status": "not_accessible",
            "discovered_figures": None,
            "license_eligible_figures": 0,
            "legally_archivable_figures": 0,
            "saved_figures": 0,
            "saved_assets": 0,
            "saved_full_size_figures": 0,
            "saved_preview_figures": 0,
            "unavailable_figures": None,
            "full_caption_matches": 0,
            "title_only_figures": 0,
            "categories": {},
            "independent_vor_status": "not_checked",
        }
        data = inv.to_dict()
        data.update(
            metadata={
                "title": doi,
                "collection_status": "detected_not_accessible",
                "collection_reason": "Publisher HTML is not accessible: " + code,
            },
            html_discovery={"input": identifier, "failure_code": code},
            counts=counts,
        )
        write_json(manifest, data)
        write_json(output / "request_log.json", {"requests": transport.events})
        return manifest, counts

    in_press = bool(re.search(rb'"articleInPress"\s*:\s*"?true', page.data, re.I))
    published = bool(article.publication_date) and not in_press
    revision = ArticleRevision(
        stable_id("html_revision", doi, page.sha256),
        "published" if published else "unknown",
        doi,
        publisher="Springer Nature",
        journal=article.journal,
        publication_date=article.publication_date,
        source_id="springer_nature_html",
        source_url=page.url,
        source_version="publisher_web",
        version_verified=published and article_snapshot is None,
        observed_at=now(),
    )
    figures, assets, rights, discovery = [], [], [], []
    counts = {
        "discovery_status": "parsed",
        "discovered_figures": len(article.figures),
        "license_eligible_figures": 0,
        "legally_archivable_figures": 0,
        "saved_figures": 0,
        "saved_assets": 0,
        "saved_full_size_figures": 0,
        "saved_preview_figures": 0,
        "unavailable_figures": 0,
        "full_caption_matches": 0,
        "title_only_figures": 0,
        "categories": {},
        "independent_vor_status": "not_checked",
    }
    for figure in article.figures:
        page_error = None
        if "/figures/" in figure.page_url and (
            not figure.caption
            or not any(r.role == "publisher_full_size" for r in figure.resources)
        ):
            try:
                detail = transport.get(figure.page_url, "figure_page")
                extra, caption = parse_detail(detail.data, detail.url, article, figure)
                known = {(r.url, r.edition) for r in figure.resources}
                figure.resources.extend(
                    r for r in extra if (r.url, r.edition) not in known
                )
                if caption and not figure.caption:
                    figure.caption, figure.caption_status = (
                        caption,
                        "full_on_figure_page",
                    )
            except (HtmlAccessError, ValueError) as error:
                page_error = (
                    error.code if isinstance(error, HtmlAccessError) else str(error)
                )
        basis, denied = local_archive_basis(article, figure)
        preferred = sorted(
            figure.resources, key=lambda r: r.role != "publisher_full_size"
        )
        fid = stable_id(
            "html_figure", revision.revision_id, figure.category, figure.ordinal
        )
        saved, full = 0, 0
        full_editions = set()
        file_errors = []
        if basis and preferred:
            counts["license_eligible_figures"] += 1
        for resource in preferred:
            if (
                resource.role == "publisher_web_preview"
                and resource.edition in full_editions
            ):
                continue
            reason = denied
            raw = None
            fmt = width = height = digest = filename = None
            if not reason:
                try:
                    fetched = transport.get(resource.url, "image")
                    fmt, width, height = image_info(fetched.data)
                    raw = fetched.data
                    digest = sha256(raw).hexdigest()
                    filename = "media/" + digest + IMAGE_FORMATS[fmt]
                    (output / "media").mkdir(exist_ok=True)
                    (output / filename).write_bytes(raw)
                    saved += 1
                    full += resource.role == "publisher_full_size"
                    if resource.role == "publisher_full_size":
                        full_editions.add(resource.edition)
                    counts["saved_assets"] += 1
                except (
                    HtmlAccessError,
                    ValueError,
                    OSError,
                    Image.DecompressionBombError,
                ) as error:
                    reason = (
                        error.code
                        if isinstance(error, HtmlAccessError)
                        else type(error).__name__
                    )
                    raw = filename = digest = None
            if reason:
                file_errors.append(reason)
            aid = stable_id("html_asset", fid, resource.url, resource.edition)
            provenance = {
                "page_url": figure.page_url,
                "article_url": page.url,
                "article_html_sha256": page.sha256,
                "declared_role": resource.role,
                "declared_width": resource.width,
                "declared_height": resource.height,
                "caption_status": figure.caption_status,
                "reason_code": reason,
                "figure_page_access_reason": page_error,
                "preview_resource_urls": [
                    r.url for r in figure.resources if r.role == "publisher_web_preview"
                ],
                "full_resource_urls": [
                    r.url for r in figure.resources if r.role == "publisher_full_size"
                ],
            }
            assets.append(
                AssetRendition(
                    aid,
                    fid,
                    source_reference=figure.locator,
                    source_url=resource.url,
                    format=fmt.lower() if fmt else None,
                    width=width,
                    height=height,
                    dimension_unit="px",
                    edition=resource.edition,
                    quality_claim=resource.role,
                    quality_evidence=figure.page_url,
                    file_path=filename,
                    file_size=len(raw) if raw is not None else None,
                    sha256=digest,
                    downloaded_at=now() if raw is not None else None,
                    status=(
                        "downloaded" if raw is not None else "detected_not_accessible"
                    ),
                    source_version="publisher_web",
                    source_version_id=revision.revision_id,
                    source_doi=doi,
                    acquisition_method=(
                        "publisher_html_full"
                        if resource.role == "publisher_full_size"
                        else "publisher_html_preview"
                    ),
                    provenance=provenance,
                )
            )
            permissions = dict.fromkeys("ABCDEFG", "unknown")
            if basis:
                permissions.update(C="allowed", E="allowed")
            rights.append(
                RightsDecision(
                    fid,
                    aid,
                    permissions=permissions,
                    article_license=article.license_url,
                    credit_line=figure.credit_line,
                    third_party=None,
                    access_basis=basis,
                    evidence_url=figure.page_url,
                    observed_at=now(),
                    restrictions=("No automatic public redistribution decision.",),
                    decision_reason=denied
                    or "Unchanged licensed image for local research; F/G remain unknown.",
                )
            )
        if not preferred:
            aid = stable_id("html_asset", fid, "link_only")
            reason = denied or page_error or "full_resource_not_declared"
            file_errors.append(reason)
            assets.append(
                AssetRendition(
                    aid,
                    fid,
                    status="detected_not_accessible",
                    source_doi=doi,
                    source_version="publisher_web",
                    source_version_id=revision.revision_id,
                    acquisition_method="publisher_html_link_only",
                    provenance={
                        "page_url": figure.page_url,
                        "article_url": page.url,
                        "caption_status": figure.caption_status,
                        "reason_code": reason,
                    },
                )
            )
            rights.append(
                RightsDecision(
                    fid,
                    aid,
                    article_license=article.license_url,
                    evidence_url=figure.page_url,
                    decision_reason=reason,
                )
            )
        figures.append(
            FigureRecord(
                fid,
                revision.revision_id,
                figure.category,
                role="explicit_publisher_html_label",
                source_label=figure.heading,
                canonical_label=canonical_label(figure.category, figure.label),
                ordinal=figure.ordinal,
                caption=figure.caption,
                caption_source="publisher_html_" + figure.caption_status,
                source_locator=figure.locator,
                evidence_url=figure.page_url,
                detection_status="downloaded" if saved else "detected_not_accessible",
                attribution=figure.credit_line,
                label_source="structured_publisher_html",
            )
        )
        counts["legally_archivable_figures"] += bool(saved)
        counts["saved_figures"] += bool(saved)
        counts["saved_full_size_figures"] += bool(full)
        counts["saved_preview_figures"] += bool(saved and not full)
        counts["unavailable_figures"] += not bool(saved)
        counts["full_caption_matches"] += figure.caption_status.startswith("full_")
        counts["title_only_figures"] += figure.caption_status == "title_only"
        counts["categories"][figure.category] = (
            counts["categories"].get(figure.category, 0) + 1
        )
        discovery.append(
            {
                **asdict(figure),
                "access_basis": basis,
                "archive_denied_reason": denied,
                "figure_page_error": page_error,
                "resource_errors": file_errors,
            }
        )
    inv = Inventory(revision, figures, assets, rights=rights)
    data = inv.to_dict()
    reason = (
        None
        if counts["saved_assets"]
        else "No publisher HTML images were archived; official links and reasons are retained."
    )
    data.update(
        metadata={
            "title": article.title,
            "abstract": article.abstract,
            "license_url": article.license_url,
            "license_text": article.license_text,
            "collection_status": (
                "downloaded" if counts["saved_assets"] else "detected_not_accessible"
            ),
            "collection_reason": reason,
            "html_sha256": page.sha256,
            "html_page_url": page.url,
            "html_source_mode": (
                "live_public_html"
                if article_snapshot is None
                else "verified_saved_public_html"
            ),
        },
        graphical_abstract={
            "status": (
                "downloaded"
                if any(
                    f.category == "graphical_abstract"
                    and f.detection_status == "downloaded"
                    for f in figures
                )
                else (
                    "detected_not_accessible"
                    if any(f.category == "graphical_abstract" for f in figures)
                    else (
                        "candidate_needs_review"
                        if article.candidates
                        else "not_found_in_source"
                    )
                )
            ),
            "reason": (
                None
                if any(f.category == "graphical_abstract" for f in figures)
                else GA_REASON
            ),
        },
        html_discovery={
            "article_url": page.url,
            "article_sha256": page.sha256,
            "figures": discovery,
            "candidate_images": article.candidates,
            "license_evidence": article.license_text,
        },
        counts=counts,
    )
    write_json(manifest, data)
    write_json(output / "request_log.json", {"requests": transport.events})
    return manifest, counts
