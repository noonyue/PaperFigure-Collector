"""Apply explicit eligibility rules and a transparent, deterministic ranking."""
from __future__ import annotations

from collections import Counter
from datetime import date
from calendar import monthrange

from journal_registry import JournalRegistry, key
from relevance_ranker import contains, normalize, rank

OPEN={"gold","diamond","hybrid","green","bronze","open"}
BLOCKED_TYPES={"correction","retraction","editorial","preprint"}


def interval(value):
    if not value: return None
    parts=value.split("-")
    try:
        year=int(parts[0])
        if len(parts)==1: return date(year,1,1),date(year,12,31)
        month=int(parts[1])
        if len(parts)==2: return date(year,month,1),date(year,month,monthrange(year,month)[1])
        day=date.fromisoformat(value)
        return day,day
    except (ValueError,TypeError):
        return None


def screen(papers,request,registry=None):
    registry=registry or JournalRegistry()
    start,end=[date.fromisoformat(request.date_range[edge]) for edge in ("start","end")]
    decisions=[]
    for paper in papers:
        matches,journal,basis=registry.matches(request.journals,paper["journal"] or "",paper["issn"])
        excluded_journal,_,_=registry.matches(request.exclude_journals,paper["journal"] or "",paper["issn"])
        expanded = request.journal_match_mode=="prefer" and request.allow_journal_expansion
        content=normalize(" ".join([paper["title"] or "",paper["abstract"] or ""]))
        score,why=rank(paper,request,matches)
        why["journal_basis"]=basis
        reject=[]
        review=[]
        if not paper["title"] or not (paper["doi"] or paper["pmid"] or paper["pmcid"]): review.append("missing_bibliographic_identity")
        if paper["article_type"] in BLOCKED_TYPES:
            reject.append("non_research_publication_notice_or_preprint")
        elif paper["article_type"] not in request.article_types:
            (review if paper["article_type"] in {"unknown","journal_article"} else reject).append("article_type_not_confirmed")
        if paper["type_conflict"]: review.append("sources_disagree_on_article_type")
        if paper["retracted"] and not request.include_retracted: reject.append("retracted_or_concern_flag")
        if paper["version_kind"]=="author_manuscript" and not request.allow_author_manuscript:
            reject.append("author_manuscript_not_requested")
        if paper["version_kind"]=="reviewed_preprint": reject.append("reviewed_preprint_not_in_formal_scope")
        if paper["identity_conflict"]: review.append("conflicting_database_identifiers")
        if paper["review_candidates"]: review.append("similar_title_year_author")
        if basis=="conflicting_issn": review.append("conflicting_journal_identity")
        elif excluded_journal or (request.journals and not matches and not expanded and paper["journal"]):
            reject.append("journal_out_of_scope")
        elif request.journals and not paper["journal"] and not matches: review.append("journal_unknown")
        if request.publishers and not paper["publisher"]:
            review.append("publisher_unknown")
        elif request.publishers and key(paper["publisher"]) not in {key(x) for x in request.publishers}:
            reject.append("publisher_out_of_scope")
        dates=interval(paper["publication_date"])
        if not dates: review.append("publication_date_unknown")
        elif dates[0]>end or dates[1]<start: reject.append("outside_date_range")
        elif dates[0]<start or dates[1]>end: review.append("date_precision_insufficient_at_boundary")
        if request.access_mode=="open_access" and paper["oa_status"] not in OPEN:
            (reject if paper["oa_status"]=="closed" else review).append("open_access_not_confirmed")
        if request.access_mode=="full_text" and paper["full_text_available"] is not True:
            review.append("full_text_not_confirmed")
        if any(contains(term,content) for term in request.exclude_terms): reject.append("excluded_topic_term")
        if score<request.relevance_threshold:
            (reject if paper["abstract"] else review).append("below_relevance_threshold")
        decision="excluded" if reject else "needs_review" if review else "included"
        decisions.append({**paper,"canonical_journal":journal,"screening_status":decision,
                          "exclusion_reason":[*reject,*review],"relevance_score":score,
                          "ranking_explanation":why,"impact_factor":"unavailable","journal_quartile":"unavailable"})
    decisions.sort(key=lambda p:(p["screening_status"]!="included",
        not p["ranking_explanation"]["journal_match"] if request.journals else False,
        -p["relevance_score"],-(int((p["publication_date"] or "0000")[:4])
                               if (p["publication_date"] or "")[:4].isdigit() else 0),
        -(p["citation_count"] or 0),p["title"] or ""))
    count=0
    for item in decisions:
        if item["screening_status"]!="included": continue
        count+=1
        if count>request.max_papers:
            item["screening_status"]="excluded"
            item["exclusion_reason"].append("max_papers_limit")
    return decisions,dict(Counter(p["screening_status"] for p in decisions))
