from journal_registry import JournalRegistry
from paper_deduplication import deduplicate
from paper_screening import screen
from research_request import make_request
from search_providers.common import PaperRecord


def record(source="pubmed", **kwargs):
    base=dict(doi="10.1234/work",pmid="11",journal="Nature",issn=["0028-0836"],abstract="Sleep deprivation disrupts circadian rhythm.",
              authors=["A Smith"],article_type="research_article",publication_date="2025-08-02",oa_status="open")
    return PaperRecord(source,source+str(kwargs.get("doi","1")),kwargs.pop("title","Sleep deprivation study"),
                       "2026-11-17T00:00:00Z",**{**base,**kwargs})


def req(**kwargs):
    return make_request({"research_topic":"Sleep","include_terms":["sleep deprivation"],
                         "date_range":{"start":"2024-01-01","end":"2026-11-17"},
                         "journals":["Nature"],**kwargs})


def test_doi_and_pmid_merge_and_keep_source_evidence():
    rows=[record(doi="10.1234/WORK"),
          record("europe_pmc",doi=None,pmcid="PMC23"),
          record("openalex",doi=None,pmid=None,pmcid="PMC23",openalex_id="W1")]
    result=deduplicate(rows)
    assert len(result)==1
    assert (result[0]["doi"],result[0]["pmcid"],result[0]["openalex_id"])==("10.1234/work","PMC23","W1")
    assert len(result[0]["source_records"])==3


def test_same_title_different_doi_stays_separate_for_review():
    results=deduplicate([record(pmid="11"),record("crossref",doi="10.1234/other",pmid="22")])
    assert len(results)==2 and all(r["review_candidates"] for r in results)
    decisions,_=screen(results,req())
    assert all(r["screening_status"]=="needs_review" for r in decisions)


def test_issn_identity_and_explicit_series():
    registry=JournalRegistry()
    assert registry.matches(["Nature"],"Nature",["0028-0836"])[0]
    assert not registry.matches(["Nature"],"Nature",["2041-1723"])[0]
    assert registry.matches(["series:Nature"],"Nature Communications",["2041-1723"])[0]
    assert not registry.matches(["Cell"],"Cellular and Molecular Life Sciences",[])[0]


def test_exclusion_reasons_date_type_retraction_journal_and_expansion():
    rows=[
        record(doi="10.1/ignored",pmid="10",title="Irrelevant figure",publication_date="2022-01-01"),
        record(pmid="11",retracted=True),
        record(doi="10.1234/review",pmid="12",article_type="review",title="Review title"),
        record(doi="10.1234/other",pmid="13",journal="Cell",issn=["0092-8674"],title="Sleep deprivation and cells"),
    ]
    decisions,_=screen(deduplicate(rows),req())
    reasons={reason for row in decisions for reason in row["exclusion_reason"]}
    assert {"outside_date_range","retracted_or_concern_flag","article_type_not_confirmed","journal_out_of_scope"} <= reasons
    expanded,_=screen(deduplicate([rows[-1]]),req(journal_match_mode="prefer",allow_journal_expansion=True))
    assert expanded[0]["screening_status"]=="included"


def test_ranking_prefers_title_match_over_citations():
    low=record(doi="10.1234/low",pmid="21",title="An experiment",citation_count=500)
    high=record(doi="10.1234/high",pmid="22",title="Sleep deprivation outcomes",citation_count=0)
    results,_=screen(deduplicate([low,high]),req(max_papers=1))
    assert results[0]["doi"]=="10.1234/high"
    assert results[0]["ranking_explanation"]["title_matches"]==["sleep deprivation"]
    assert results[1]["exclusion_reason"]==["max_papers_limit"]
