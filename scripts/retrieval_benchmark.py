#!/usr/bin/env python3
"""Evaluate DOI retrieval against a versioned, independently judged reference set."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from records import read_json, write_json
from vor_audit import normalize_doi


def judgments(path: Path, *, provisional=False) -> dict:
    """Human-confirmed judgments are the default. Unreviewed items stay unjudged."""
    accepted = {"human_confirmed"}
    if provisional:
        accepted.add("assistant_reviewed")
    result = {}
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            doi = normalize_doi(row["doi"])
            if not doi or row["relevance"] not in {"relevant", "irrelevant", "uncertain"}:
                raise ValueError("Each reference needs a valid DOI and explicit relevance")
            if not row.get("reviewer") or not row.get("evidence_url") or not row.get("reason"):
                raise ValueError("Judgments require reviewer, evidence and reasons")
            key = row["topic"], doi
            if key in seen:
                raise ValueError("Duplicate topic/DOI judgment")
            seen.add(key)
            if row["review_status"] not in accepted or row["relevance"] == "uncertain":
                continue
            for field in ("journal_match", "eligible"):
                if row[field] not in {"yes", "no", "unknown"}:
                    raise ValueError("Invalid eligibility or journal judgment")
            result[key] = row
    return result


def ratio(numerator: int, denominator: int):
    return numerator / denominator if denominator else None


def unique_dois(rows):
    return list(dict.fromkeys(doi for row in rows if (doi := normalize_doi(row.get("doi")))))


def evaluate(topic: str, records: list[dict], reference: dict, *, k=(5, 10)) -> dict:
    """Preserve input rank. Unknown judgments are never treated as irrelevant."""
    ranked = unique_dois(records)
    gold = {doi: label for (label_topic, doi), label in reference.items() if label_topic == topic}
    relevant = {doi for doi, label in gold.items() if label["relevance"] == "relevant" and label["eligible"] == "yes"}
    known = {doi for doi, label in gold.items()
             if label["relevance"] == "irrelevant" or label["eligible"] in {"yes", "no"}}
    tp = len(set(ranked) & relevant)
    judged = len(set(ranked) & known)
    unknown = len(ranked) - judged
    precision = ratio(tp, len(ranked)) if ranked and not unknown else None
    recall = ratio(tp, len(relevant))
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None and precision + recall else
          0.0 if precision == 0 and recall is not None else None)
    output = {
        "topic": topic, "raw_records": len(records), "unique_dois": len(ranked),
        "records_without_doi": sum(normalize_doi(row.get("doi")) is None for row in records),
        "duplicate_rate_doi_records": ratio(sum(bool(normalize_doi(row.get("doi"))) for row in records)-len(ranked),
                                          sum(bool(normalize_doi(row.get("doi"))) for row in records)),
        "reference_relevant_count": len(relevant), "true_positives": tp, "judged": judged, "unjudged": unknown,
        "precision": precision, "precision_judged_only": ratio(tp, judged),
        "precision_lower_bound": ratio(tp, len(ranked)),
        "precision_upper_bound": ratio(tp + unknown, len(ranked)),
        "recall_reference_set": recall, "f1": f1,
        "missed_reference_dois": sorted(relevant-set(ranked)), "precision_at_k": {},
    }
    for cutoff in k:
        if cutoff < 1:
            raise ValueError("K must be positive")
        top = ranked[:cutoff]
        good = len(set(top) & relevant)
        unjudged = len(set(top)-known)
        output["precision_at_k"][str(cutoff)] = {
            "retrieved": len(top), "unjudged": unjudged,
            "value": good/cutoff if len(top) == cutoff and not unjudged else None,
            "precision_at_available": good/len(top) if top and not unjudged else None,
        }
    pairs = {}
    for row in records:
        doi = normalize_doi(row.get("doi"))
        if doi in gold and gold[doi]["journal_match"] in {"yes", "no"} and type(row.get("journal_match")) is bool:
            key = doi, row["journal_match"]
            pairs[key] = row["journal_match"] == (gold[doi]["journal_match"] == "yes")
    output["journal_match_comparisons"] = len(pairs)
    output["journal_match_accuracy"] = ratio(sum(pairs.values()), len(pairs))
    return output


def contributions(topic: str, providers: dict[str, list[dict]], reference: dict) -> dict:
    relevant = {doi for (query, doi), row in reference.items()
                if query == topic and row["relevance"] == "relevant" and row["eligible"] == "yes"}
    pools = {name: set(unique_dois(rows)) for name, rows in providers.items()}
    result = {}
    for name, found in pools.items():
        others = set().union(*(values for other, values in pools.items() if other != name))
        unique = found - others
        result[name] = {
            "unique_dois": len(unique), "unique_relevant_yield": len(unique & relevant) if relevant else None,
            "relevant_dois": sorted(unique & relevant),
            "relevant_retrieved": len(found & relevant) if relevant else None,
            "unjudged_unique": len(unique - {doi for (q, doi) in reference if q == topic}),
            "definition": "Exclusive relevant DOI yield relative to the other providers at this fixed query budget",
        }
    return result


def benchmark(data: dict, reference: dict) -> dict:
    rows = data["runs"]
    results = []
    for run in rows:
        metric = evaluate(run["topic"], run["records"], reference)
        if run.get("error"):
            for key in ("precision", "precision_judged_only", "precision_lower_bound", "precision_upper_bound",
                        "recall_reference_set", "f1"):
                metric[key] = None
            metric["missed_reference_dois"] = None
        topic_reference = {key: {**value, "eligible": "yes"} for key, value in reference.items()}
        topic_metric = evaluate(run["topic"], run["records"], topic_reference)
        metric["topical_precision_at_5"] = (None if run.get("error") else
            topic_metric["precision_at_k"]["5"]["value"])
        metric["metric_target"] = "Original relevant studies eligible for the declared journal/date/access scope"
        results.append({**metric, "provider": run["provider"], "mode": run["mode"],
                        "stage": run.get("stage", "retrieved"),
                        "error": run.get("error"), "retrieved_at": run.get("retrieved_at")})
    yields = []
    for topic in sorted({row["topic"] for row in rows}):
        for mode in sorted({row["mode"] for row in rows}):
            pools = {row["provider"]: row["records"] for row in rows if
                     row["topic"] == topic and row["mode"] == mode and row.get("stage", "retrieved") == "retrieved"}
            if len(pools) > 1:
                failed = [row["provider"] for row in rows if row["topic"] == topic and row["mode"] == mode
                          and row.get("stage", "retrieved") == "retrieved" and row.get("error")]
                yields.append({"topic": topic, "mode": mode, "all_providers_successful": not failed,
                               "failed_providers": failed, "providers": contributions(topic, pools, reference)})
    return {"reference_judgments": len(reference), "results": results, "provider_contributions": yields}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", required=True, type=Path)
    parser.add_argument("--judgments", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--include-assistant-reviewed", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output path")
    reference = judgments(args.judgments, provisional=args.include_assistant_reviewed)
    result = benchmark(read_json(args.runs), reference)
    result["provisional"] = args.include_assistant_reviewed
    result["recall_scope"] = "Only the eligible, relevant DOI reference set declared in this evaluation"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.output, result)


if __name__ == "__main__":
    main()
