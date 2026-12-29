"""Real-caption QA and explicit, hash-bound human review import."""

from __future__ import annotations
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from html import escape
from pathlib import Path
import argparse
import csv
import json
import re
from bilingual_text import BilingualText
from bilingual_reports import document, ui
from scientific_glossary import ScientificGlossary, encode_translation
from translation_engine import timestamp
from gallery_data import safe_url, doi_link

CHECKS = (
    "source_integrity",
    "numbers_units_statistics",
    "panel_labels_order",
    "scientific_terms",
    "no_added_conclusions",
    "experimental_conditions",
    "semantic_equivalence",
)


def digest(text):
    return sha256(text.encode("utf8")).hexdigest()


def apply_human_reviews(data, review_rows):
    """Only explicit user-supplied complete review decisions can mark human_reviewed."""
    by_id = {row["id"]: row for row in review_rows}
    if len(by_id) != len(review_rows):
        raise ValueError("Duplicate review IDs")
    known = {row["id"] for row in data["records"]}
    if set(by_id) - known:
        raise ValueError("Unknown review ID")
    output = {**data, "records": []}
    for row in data["records"]:
        review = by_id.get(row["id"])
        candidate = BilingualText.from_dict(row["bilingual"])
        current = dict(row)
        if (
            "original_text" in row and row["original_text"] != candidate.original_text
        ) or (
            "source_sha256" in row and row["source_sha256"] != candidate.source_sha256
        ):
            raise ValueError("QC row source differs from bilingual source")
        if review and review.get("verdict", "pending") not in {
            "",
            "pending",
            "pass",
            "fail",
        }:
            raise ValueError("Invalid human review verdict")
        if review and review.get("verdict") in {"pass", "fail"}:
            if "original_text" not in row or "source_sha256" not in row:
                raise ValueError(
                    "Human review requires the original QC row and source hash"
                )
            if review.get("source_sha256") != candidate.source_sha256 or review.get(
                "translation_sha256"
            ) != digest(candidate.zh_text or ""):
                raise ValueError("Review source or translation hash mismatch")
            if (
                not review.get("reviewer", "").strip()
                or not review.get("review_note", "").strip()
            ):
                raise ValueError("Review requires named reviewer and evidence note")
            history = list(row.get("review_history", []))
            history.append(
                {
                    "reviewer": review["reviewer"].strip(),
                    "verdict": review["verdict"],
                    "review_note": review["review_note"],
                    "reviewed_at": timestamp(),
                    "source_sha256": candidate.source_sha256,
                    "translation_sha256": digest(candidate.zh_text or ""),
                }
            )
            current["review_history"] = history
            if review["verdict"] == "fail":
                if not any(review.get(key) == "fail" for key in CHECKS):
                    raise ValueError(
                        "Rejected review requires at least one failed check"
                    )
                candidate = replace(
                    candidate,
                    zh_status="machine_translated",
                    reviewer=None,
                    reviewed_at=None,
                    issues=(*candidate.issues, "human_review_rejected"),
                )
                current.update(
                    bilingual=candidate.to_dict(),
                    human_review_status="fail",
                    reviewer=review["reviewer"],
                    review_note=review["review_note"],
                )
                output["records"].append(current)
                continue
            if not all(review.get(key) == "pass" for key in CHECKS):
                raise ValueError("All seven human review checks must pass explicitly")
            if not candidate.zh_text or candidate.zh_status not in {
                "machine_translated",
                "human_reviewed",
            }:
                raise ValueError("No completed Chinese translation to review")
            candidate = replace(
                candidate,
                zh_status="human_reviewed",
                issues=tuple(
                    x for x in candidate.issues if x != "human_review_rejected"
                ),
                reviewer=review["reviewer"].strip(),
                reviewed_at=timestamp(),
            )
            current.update(
                bilingual=candidate.to_dict(),
                human_review_status="pass",
                reviewer=review["reviewer"],
                review_note=review["review_note"],
            )
        output["records"].append(current)
    return output


def build_qc(data, output):
    # Validate every row before creating any review artifacts (also under python -O).
    for row in data["records"]:
        value = BilingualText.from_dict(row["bilingual"])
        if (
            row.get("original_text") != value.original_text
            or row.get("source_sha256") != value.source_sha256
        ):
            raise ValueError("QC row source differs from bilingual source")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    glossary = ScientificGlossary(
        Path(__file__).resolve().parents[1] / "config/scientific_glossary.yaml"
    )
    records = []
    body = [
        "<h1>"
        + ui("真实图注翻译人工抽查", "Human review of real caption translations")
        + "</h1>",
        "<p>"
        + ui(
            "译文显示实际记录的翻译与审核状态；自动核查不能代替人工语义审核。",
            "Translation and review states are shown as recorded; automated checks do not replace human semantic review.",
        )
        + "</p>",
    ]
    audit = []
    review_template = []
    for row in data["records"]:
        bi = BilingualText.from_dict(row["bilingual"])
        source_url = safe_url(row.get("source_url")) or doi_link(row.get("doi")) or ""
        valid = True
        try:
            for original, translated in zip(
                re.split(r"\r?\n", bi.original_text),
                re.split(r"\r?\n", bi.zh_text or ""),
            ):
                _, tokens = glossary.protect(original, "zh-CN")
                glossary.restore(
                    encode_translation(translated, tokens, source_text=original), tokens
                )
        except ValueError:
            valid = False
        values = {
            "id": row["id"],
            "doi": row["doi"],
            "source_integrity": True,
            "numeric_multiset": Counter(re.findall(r"\d+(?:\.\d+)?", bi.original_text))
            == Counter(re.findall(r"\d+(?:\.\d+)?", bi.zh_text or "")),
            "line_breaks": bi.original_text.count("\n")
            == (bi.zh_text or "").count("\n"),
            "protected_terms_and_panels": valid,
            "human_review_status": row.get("human_review_status", "pending"),
        }
        audit.append(values)
        index = len(records)
        records.append(bi.to_dict())
        body.append(
            "<section><h2>"
            + escape(row["id"] + " · " + row["figure_label"])
            + "</h2><p>"
            + escape(row["doi"])
            + " · "
            + escape(row["revision_id"])
            + "</p>"
            + '<a rel="noreferrer" href="'
            + escape(source_url, quote=True)
            + '">'
            + ui("来源证据", "Source evidence")
            + "</a>"
            + '<div data-bi="'
            + str(index)
            + '">'
            + escape(bi.original_text)
            + "</div>"
            + "<p>"
            + ui("人工结论", "Human decision")
            + ": "
            + escape(row.get("human_review_status", "pending"))
            + "</p></section>"
        )
        review_template.append(
            {
                "id": row["id"],
                "doi": row["doi"],
                "source_sha256": bi.source_sha256,
                "translation_sha256": digest(bi.zh_text or ""),
                "reviewer": "",
                "verdict": "pending",
                "review_note": "",
                **{key: "" for key in CHECKS},
            }
        )
    (output / "caption_review.html").write_text(
        document(output, "真实图注审核 / Real caption review", "".join(body), records),
        encoding="utf8",
    )
    (output / "automated_checks.json").write_text(
        json.dumps({"records": audit}, ensure_ascii=False, indent=2), encoding="utf8"
    )
    path = output / "human_review_template.csv"
    if not path.exists():
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(
                stream, list(review_template[0]) if review_template else ["id"]
            )
            writer.writeheader()
            writer.writerows(review_template)
    return audit


def main():
    parser = argparse.ArgumentParser(
        description="真实图注核查 / Real caption translation QC"
    )
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--apply-review",
        type=Path,
        help="Explicit human CSV decisions; no automatic approval",
    )
    args = parser.parse_args()
    data = json.loads(args.input.read_text(encoding="utf-8-sig"))
    if args.apply_review:
        with args.apply_review.open(encoding="utf-8-sig", newline="") as f:
            data = apply_human_reviews(data, list(csv.DictReader(f)))
    checks = build_qc(data, args.output)
    if args.apply_review:
        (args.output / "reviewed_translations.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8"
        )
    print("真实图注 / Real captions:", len(checks), args.output / "caption_review.html")


if __name__ == "__main__":
    main()
