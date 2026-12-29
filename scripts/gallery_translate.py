"""Complete pending companion text in an existing gallery, without touching images."""

from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import tempfile

from bilingual_text import BilingualText
from gallery_generator import render
from translation_engine import TranslationEngine

_REQUIRED = {
    "original_text",
    "source_language",
    "zh_text",
    "en_text",
    "zh_status",
    "en_status",
    "source_sha256",
    "translation_method",
}
_DONE = {"source_original", "machine_translated", "human_reviewed", "not_applicable"}


def bilingual_records(value):
    if isinstance(value, dict):
        if _REQUIRED <= value.keys():
            yield value
        else:
            for child in value.values():
                yield from bilingual_records(child)
    elif isinstance(value, list):
        for child in value:
            yield from bilingual_records(child)


def validate_source_bindings(data):
    """Reject stale companions when a gallery source field has changed."""

    def check(companion, source, location):
        if isinstance(companion, dict) and _REQUIRED <= companion.keys():
            expected = "" if source is None else str(source)
            if companion["original_text"] != expected:
                raise ValueError(f"Bilingual source binding mismatch: {location}")

    bilingual = data.get("bilingual", {})
    check(bilingual.get("title"), data.get("title"), "gallery.title")
    for index, error in enumerate(data.get("errors", [])):
        check(error.get("bilingual"), error.get("error"), f"errors[{index}]")
        copies = bilingual.get("errors", [])
        if index < len(copies):
            check(copies[index], error.get("error"), f"bilingual.errors[{index}]")
    for index, article in enumerate(data.get("articles", [])):
        companions = article.get("bilingual", {})
        for key, source_key in (
            ("title", "title"),
            ("abstract", "abstract"),
            ("graphical_abstract_description", "ga_reason"),
            ("collection_reason", "collection_reason"),
        ):
            check(
                companions.get(key), article.get(source_key), f"articles[{index}].{key}"
            )
        for number, figure in enumerate(article.get("figures", [])):
            record = figure["record"]
            companions = figure.get("bilingual", {})
            check(
                companions.get("title"),
                record.get("title") or record.get("source_label") or "",
                f"articles[{index}].figures[{number}].title",
            )
            check(
                companions.get("caption"),
                record.get("caption"),
                f"articles[{index}].figures[{number}].caption",
            )


def pending(record):
    return bool(record["original_text"]) and any(
        record[key] in {"pending", "failed"} for key in ("zh_status", "en_status")
    )


def _stage(path, text):
    handle, name = tempfile.mkstemp(
        prefix=".translation-", suffix=".tmp", dir=path.parent
    )
    try:
        if isinstance(text, bytes):
            with os.fdopen(handle, "wb") as stream:
                stream.write(text)
        else:
            with os.fdopen(handle, "w", encoding="utf8", newline="\n") as stream:
                stream.write(text)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return Path(name)


def complete_gallery(folder, engine):
    folder = Path(folder).resolve()
    data_path = folder / "gallery_data.json"
    index_path = folder / "index.html"
    raw = data_path.read_bytes()
    report_path = folder / "translation_completion.json"
    original_files = {data_path: raw, index_path: index_path.read_bytes()}
    original_files[report_path] = (
        report_path.read_bytes() if report_path.exists() else None
    )
    data = json.loads(raw.decode("utf-8-sig"))
    validate_source_bindings(data)
    original = list(bilingual_records(data))
    # Reject inconsistent sources before changing either deliverable.
    for item in original:
        BilingualText.from_dict(item)
    updated = deepcopy(data)
    completed = 0
    for item in bilingual_records(updated):
        if not pending(item):
            continue
        before = dict(item)
        result = engine.translate(before["original_text"], existing=before).to_dict()
        if (
            result["original_text"] != before["original_text"]
            or result["source_sha256"] != before["source_sha256"]
        ):
            raise ValueError("Translation changed the original source")
        # Retain completed or reviewed languages and their review evidence.
        for prefix in ("zh", "en"):
            if before[prefix + "_status"] in _DONE:
                result[prefix + "_text"] = before[prefix + "_text"]
                result[prefix + "_status"] = before[prefix + "_status"]
        if "human_reviewed" in (before["zh_status"], before["en_status"]):
            result["reviewer"] = before.get("reviewer")
            result["reviewed_at"] = before.get("reviewed_at")
        BilingualText.from_dict(result)
        completed += not pending(result)
        item.clear()
        item.update(result)
    after = list(bilingual_records(updated))
    if [(r["original_text"], r["source_sha256"]) for r in original] != [
        (r["original_text"], r["source_sha256"]) for r in after
    ]:
        raise ValueError("Bilingual sources changed during completion")
    report = {
        "at": datetime.now(timezone.utc).isoformat(),
        "before_pending": sum(pending(r) for r in original),
        "completed": completed,
        "remaining": sum(pending(r) for r in after),
        "zh_status": dict(Counter(r["zh_status"] for r in after)),
        "source_texts_unchanged": len(after),
        "image_files_written": 0,
    }
    payload = json.dumps(updated, ensure_ascii=False, indent=2) + "\n"
    new_index = render(updated)
    # Prepare all outputs before replacing any. Images are not opened.
    staged = []
    replaced = []
    try:
        staged.append((_stage(data_path, payload), data_path))
        staged.append((_stage(index_path, new_index), index_path))
        staged.append(
            (
                _stage(
                    report_path, json.dumps(report, ensure_ascii=False, indent=2) + "\n"
                ),
                report_path,
            )
        )
        for source, target in staged:
            os.replace(source, target)
            replaced.append(target)
    except BaseException:
        # Windows may lock an output. Restore every already-replaced file.
        for target in reversed(replaced):
            if original_files[target] is None:
                target.unlink(missing_ok=True)
                continue
            rollback = _stage(target, original_files[target])
            try:
                os.replace(rollback, target)
            finally:
                rollback.unlink(missing_ok=True)
        raise
    finally:
        for source, _ in staged:
            source.unlink(missing_ok=True)
    return report


def main():
    parser = argparse.ArgumentParser(
        description="补齐图库译文 / Complete pending gallery translations"
    )
    parser.add_argument("--gallery", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    result = complete_gallery(args.gallery, TranslationEngine.configured(args.config))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
