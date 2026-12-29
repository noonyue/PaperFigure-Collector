"""OpenAlex works search with keyword and semantic modes."""
from __future__ import annotations
import os

from search_providers.common import PaperRecord, article_type, boolean_query, clean, identifier, normalize_doi

NAME="openalex"
URL="https://api.openalex.org/works"

def parse(row, when):
    ids=row.get("ids") or {}
    location=row.get("primary_location") or {}
    source=location.get("source") or {}
    oa=row.get("open_access") or {}
    best=row.get("best_oa_location") or {}
    inverted=row.get("abstract_inverted_index") or {}
    abstract=" ".join(word for _,word in sorted((i,w) for w,positions in inverted.items() for i in positions))
    types=[row.get("type") or ""]
    sc=row.get("is_retracted")
    return PaperRecord(NAME,row["id"],clean(row.get("display_name") or row.get("title")),when,
        doi=normalize_doi(row.get("doi")),pmid=identifier(ids.get("pmid"),r"\d+"),
        pmcid=identifier(ids.get("pmcid"),r"PMC\d+"),openalex_id=identifier(row["id"],r"W\d+"),abstract=abstract,
        authors=[x["author"]["display_name"] for x in row.get("authorships",[]) if (x.get("author") or {}).get("display_name")],
        journal=source.get("display_name") or "",issn=source.get("issn") or [],
        publisher=source.get("host_organization_name") or "",publication_date=row.get("publication_date"),
        article_type=article_type(types,abstract,row.get("display_name") or ""),source_types=types,
        citation_count=row.get("cited_by_count"),oa_status=oa.get("oa_status") or "unknown",
        license=best.get("license"),full_text_url=oa.get("oa_url") or best.get("landing_page_url"),
        full_text_available=True if oa.get("oa_url") else None,retracted=sc,
        version_kind="unknown")

def search(client, req):
    cursor="*"
    remaining=req.candidate_limit
    key_available=bool(os.environ.get("OPENALEX_API_KEY","").strip())
    field="search.semantic" if req.openalex_mode=="semantic" else "search"
    terms=req.query_text if field.endswith("semantic") else boolean_query(req)
    dates=req.date_range
    if req.openalex_mode=="semantic":
        # Vector search supports publication_year, capped at 50 and without cursor paging.
        response=client.json(NAME,URL,{"search.semantic":req.query_text,
            "filter":f"publication_year:{dates['start'][:4]}-{dates['end'][:4]}",
            "per-page":min(remaining,50)})
        client.hits[NAME]=(response.get("meta") or {}).get("count")
        for row in (response.get("results") or [])[:min(remaining,50)]:
            yield parse(row,client.retrieved_at)
        return
    while remaining>0:
        # Without a key, the first requested cursor page is still a valid basic query.
        params={field:terms,"filter":f"from_publication_date:{dates['start']},to_publication_date:{dates['end']}",
                "per-page":min(remaining,100),"cursor":cursor}
        response=client.json(NAME,URL,params)
        meta=response.get("meta") or {}
        client.hits[NAME]=meta.get("count")
        rows=response.get("results") or []
        for row in rows[:remaining]: yield parse(row,client.retrieved_at)
        remaining-=len(rows)
        following=meta.get("next_cursor")
        if not rows or not following or following==cursor or not key_available: break
        cursor=following
