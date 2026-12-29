import csv

import pytest

from retrieval_benchmark import benchmark, contributions, evaluate, judgments


def gold(topic="q"):
    return {(topic, "10.1234/a"): {"relevance": "relevant", "eligible": "yes", "journal_match": "yes"},
            (topic, "10.1234/b"): {"relevance": "irrelevant", "eligible": "no", "journal_match": "no"},
            (topic, "10.1234/c"): {"relevance": "relevant", "eligible": "yes", "journal_match": "yes"}}


def test_metrics_fixed_denominators_and_rank():
    rows = [{"doi": "https://doi.org/10.1234/A", "journal_match": True},
            {"doi": "10.1234/a"}, {"doi": "10.1234/b", "journal_match": False}]
    result = evaluate("q", rows, gold(), k=(1, 2, 5))
    assert result["precision"] == .5
    assert result["recall_reference_set"] == .5
    assert result["f1"] == .5
    assert result["duplicate_rate_doi_records"] == pytest.approx(1/3)
    assert result["precision_at_k"]["1"]["value"] == 1
    assert result["precision_at_k"]["5"]["value"] is None
    assert result["journal_match_accuracy"] == 1


def test_unknown_is_never_counted_as_negative():
    result = evaluate("q", [{"doi": "10.1234/a"}, {"doi": "10.1234/unjudged"}], gold())
    assert result["precision"] is None and result["f1"] is None
    assert result["precision_judged_only"] == 1
    assert result["precision_lower_bound"] == .5
    assert result["precision_upper_bound"] == 1
    assert result["recall_reference_set"] == .5


def test_exclusive_provider_yield_is_order_independent():
    sources = {"p1": [{"doi": "10.1234/a"}, {"doi": "10.1234/c"}],
               "p2": [{"doi": "10.1234/a"}]}
    result = contributions("q", sources, gold())
    assert result["p1"]["unique_relevant_yield"] == 1
    assert result["p2"]["unique_relevant_yield"] == 0


def test_human_gate_and_duplicate_reference(tmp_path):
    path = tmp_path/"gold.csv"
    fields = ["topic", "doi", "relevance", "eligible", "journal_match", "reviewer", "review_status", "evidence_url", "reason"]
    row = dict(zip(fields, ["q", "10.1234/a", "relevant", "yes", "yes", "assistant", "assistant_reviewed", "https://doi.org/10.1234/a", "Reviewed abstract"]))
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerow(row)
    assert judgments(path) == {}
    assert len(judgments(path, provisional=True)) == 1
    with path.open("a", newline="") as stream:
        csv.DictWriter(stream, fields).writerow(row)
    with pytest.raises(ValueError, match="Duplicate"):
        judgments(path, provisional=True)


def test_failed_semantic_run_and_empty_reference_are_explicit():
    data = {"runs": [{"topic": "q", "provider": "openalex", "mode": "semantic",
                       "records": [], "error": "HTTP 401"}]}
    result = benchmark(data, {})
    assert result["results"][0]["precision"] is None
    assert result["results"][0]["recall_reference_set"] is None
    assert result["results"][0]["error"] == "HTTP 401"
