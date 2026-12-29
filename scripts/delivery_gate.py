"""Verify real offline media and complete companion text before final delivery."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re

from PIL import Image
from lxml import html as html_parser
from bilingual_text import BilingualText
from gallery_preview import resolve_media
from gallery_translate import bilingual_records, validate_source_bindings

DONE = {"source_original", "machine_translated", "human_reviewed"}


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def snapshot(folder):
    """Bind browser results to the current HTML, data, and executable UI assets."""
    folder = Path(folder)
    names = [
        "index.html",
        "gallery_data.json",
        "assets/gallery.js",
        "assets/gallery.css",
        "assets/bilingual.js",
        "assets/bilingual.css",
    ]
    return {name: digest(resolve_media(folder, name)) for name in names}


def companion_problems(data):
    problems = []

    def check(source, record, location):
        if source is None or not str(source).strip():
            return
        try:
            item = BilingualText.from_dict(record)
            if item.original_text != str(source):
                raise ValueError("source binding mismatch")
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            problems.append("invalid_companion:" + location + ":" + str(error))

    check(data.get("title"), data.get("bilingual", {}).get("title"), "gallery.title")
    for index, error in enumerate(data.get("errors", [])):
        check(error.get("error"), error.get("bilingual"), f"errors[{index}]")
    for index, article in enumerate(data.get("articles", [])):
        for name, source in {
            "title": article.get("title"),
            "abstract": article.get("abstract"),
            "graphical_abstract_description": article.get("ga_reason"),
            "collection_reason": article.get("collection_reason"),
        }.items():
            check(
                source,
                article.get("bilingual", {}).get(name),
                f"article[{index}].{name}",
            )
        for number, figure in enumerate(article.get("figures", [])):
            record = figure["record"]
            for name, source in (
                ("title", record.get("title") or record.get("source_label")),
                ("caption", record.get("caption")),
            ):
                check(
                    source,
                    figure.get("bilingual", {}).get(name),
                    f"article[{index}].figure[{number}].{name}",
                )
    return problems


def translation_problems(data):
    problems = companion_problems(data)
    for item in bilingual_records(data):
        try:
            BilingualText.from_dict(item)
        except (ValueError, TypeError, KeyError) as error:
            problems.append("invalid_bilingual_record:" + str(error))
            continue
        if not item["original_text"].strip():
            continue
        for prefix in ("zh", "en"):
            if (
                item[prefix + "_status"] not in DONE
                or not (item.get(prefix + "_text") or "").strip()
            ):
                problems.append(
                    prefix + "_translation_incomplete:" + item["source_sha256"]
                )
        if re.search(r"[a-z]{3}", item["original_text"]) and not re.search(
            r"[\u3400-\u9fff]", item.get("zh_text") or ""
        ):
            problems.append("chinese_text_missing:" + item["source_sha256"])
    return problems


def pending_batch(data):
    errors = companion_problems(data)
    if errors:
        raise ValueError("; ".join(errors))
    rows = {}
    for item in bilingual_records(data):
        BilingualText.from_dict(item)
        if not item["original_text"].strip():
            continue
        for language, prefix in (("zh-CN", "zh"), ("en", "en")):
            if item[prefix + "_status"] in {"pending", "failed"}:
                key = (item["source_sha256"], language)
                rows[key] = {
                    "id": item["source_sha256"] + ":" + language,
                    "source_sha256": item["source_sha256"],
                    "original_text": item["original_text"],
                    "target_language": language,
                    "translated_text": "",
                }
    return {
        "translator_or_model": "configure-before-import",
        "human_reviewed": False,
        "translations": list(rows.values()),
    }


def inspect_gallery(folder, *, browser_report=None, include_supplementary=False):
    folder = Path(folder).resolve()
    data = json.loads((folder / "gallery_data.json").read_text(encoding="utf-8-sig"))
    problems, gaps = translation_problems(data), []
    try:
        validated_snapshot = snapshot(folder)
    except (OSError, ValueError):
        validated_snapshot = {}
        problems.append("gallery_snapshot_unavailable")
    try:
        document = html_parser.fromstring(
            (folder / "index.html").read_text(encoding="utf8")
        )
        scripts = document.xpath("//script[@id='gallery-data']")
        if len(scripts) != 1 or json.loads(scripts[0].text or "") != data:
            problems.append("html_embedded_data_mismatch")
    except (OSError, ValueError):
        problems.append("html_embedded_data_invalid")
    try:
        validate_source_bindings(data)
    except (ValueError, KeyError, TypeError) as error:
        problems.append("source_binding: " + str(error))
    records = list(bilingual_records(data))
    count, categories, media_hashes, papers_with_images = 0, Counter(), {}, 0
    for article in data.get("articles", []):
        article_images = 0
        required = {
            "title": article.get("title"),
            "abstract": article.get("abstract"),
            "graphical_abstract_description": article.get("ga_reason"),
            "collection_reason": article.get("collection_reason"),
        }
        for name, source in required.items():
            if source and not isinstance(article.get("bilingual", {}).get(name), dict):
                problems.append("missing_companion:article." + name)
        for figure in article.get("figures", []):
            record = figure["record"]
            for name, source in (
                ("title", record.get("title") or record.get("source_label")),
                ("caption", record.get("caption")),
            ):
                if source and not isinstance(
                    figure.get("bilingual", {}).get(name), dict
                ):
                    problems.append("missing_companion:figure." + name)
            if record.get("category") == "supplementary" and not include_supplementary:
                problems.append("unexpected_supplementary")
            for asset in figure.get("assets", []):
                if not asset.get("verified"):
                    if asset.get("record", {}).get("status") == "downloaded":
                        problems.append(
                            "claimed_download_missing:" + str(asset.get("key"))
                        )
                    continue
                try:
                    original = resolve_media(folder, asset.get("original") or "")
                    preview = resolve_media(folder, asset.get("preview") or "")
                    enlarge = resolve_media(folder, asset.get("enlarge") or "")
                    actual = digest(original)
                    if actual != asset["record"].get("sha256"):
                        raise ValueError("original_sha256_mismatch")
                    for image_path in (preview, enlarge):
                        with Image.open(image_path) as image:
                            image.verify()
                    media_hashes[asset["original"]] = actual
                    media_hashes[asset["preview"]] = digest(preview)
                    media_hashes[asset["enlarge"]] = digest(enlarge)
                    count += 1
                    article_images += 1
                    categories[record["category"]] += 1
                except (
                    OSError,
                    ValueError,
                    KeyError,
                    Image.DecompressionBombError,
                ) as error:
                    problems.append(
                        "media_invalid:" + str(asset.get("key")) + ":" + str(error)
                    )
        papers_with_images += bool(article_images)
        if not article_images:
            reason = article.get("collection_reason")
            if not reason:
                problems.append("missing_access_reason:" + str(article.get("title")))
            gaps.append(
                {"doi": article.get("revision", {}).get("doi"), "reason": reason}
            )
    if not count:
        problems.append("no_viewable_figures")
    if data.get("errors"):
        problems.append("unresolved_input_errors")
    browser_ok = False
    if browser_report:
        try:
            browser = json.loads(Path(browser_report).read_text(encoding="utf-8-sig"))
            browser_ok = (
                browser.get("passed") is True
                and browser.get("snapshot") == validated_snapshot
                and bool(validated_snapshot)
                and snapshot(folder) == validated_snapshot
                and browser.get("media_hashes") == media_hashes
            )
        except (OSError, ValueError, KeyError):
            pass
    if not browser_ok:
        problems.append("current_offline_browser_validation_required")
    result = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "status": (
            "in_progress" if problems else "ready_with_access_gaps" if gaps else "ready"
        ),
        "ready": not problems,
        "papers": len(data.get("articles", [])),
        "papers_with_figures": papers_with_images,
        "verified_viewable_assets": count,
        "categories": dict(categories),
        "access_gaps": gaps,
        "zh_status": dict(Counter(x["zh_status"] for x in records)),
        "en_status": dict(Counter(x["en_status"] for x in records)),
        "problems": sorted(set(problems)),
        "browser_verified": browser_ok,
        "media_hashes": media_hashes,
        "snapshot": validated_snapshot,
        "publication_completeness": "requires_independent_version_of_record_audit",
        "translation_review": "machine translation is not human review",
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gallery", required=True, type=Path)
    parser.add_argument("--browser-report", type=Path)
    parser.add_argument("--include-supplementary", action="store_true")
    parser.add_argument("--export-pending", type=Path)
    args = parser.parse_args()
    if args.export_pending:
        data = json.loads(
            (args.gallery / "gallery_data.json").read_text(encoding="utf8")
        )
        result = pending_batch(data)
        args.export_pending.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8"
        )
        print("Pending translation records:", len(result["translations"]))
        return
    result = inspect_gallery(
        args.gallery,
        browser_report=args.browser_report,
        include_supplementary=args.include_supplementary,
    )
    (args.gallery / "delivery_report.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print(
        json.dumps(
            {k: v for k, v in result.items() if k != "media_hashes"}, ensure_ascii=False
        )
    )
    raise SystemExit(0 if result["ready"] else 2)


if __name__ == "__main__":
    main()
