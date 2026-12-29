"""Crossref bibliographic candidate search and exact DOI verification."""
from urllib.parse import quote

from search_providers.common import PaperRecord,article_type,clean,normalize_doi

NAME="crossref"
URL="https://api.crossref.org/works"

def first(values):
    return values[0] if isinstance(values,list) and values else ""

def parse(row,when):
    doi=normalize_doi(row.get("DOI"))
    title=clean(first(row.get("title")))
    abstract=clean(row.get("abstract"))
    types=[row.get("type") or ""]
    dates=first((row.get("published") or row.get("issued") or {}).get("date-parts"))
    published="-".join([str(dates[0]),*(str(x).zfill(2) for x in dates[1:])]) if dates else None
    updates=row.get("update-to") or []
    is_retracted=any("retract" in str(x.get("type","")).casefold() for x in updates) or (
        "retraction" in title.casefold() and title.casefold().startswith("retract"))
    if is_retracted and title.casefold().startswith("retract"): types=["retraction"]
    license_info=row.get("license") or []
    license_url=next((x.get("URL") for x in license_info if x.get("content-version")=="vor"),None)
    return PaperRecord(NAME,doi or row.get("URL") or title,title,when,doi=doi,abstract=abstract,
        authors=[" ".join(a.get(field,"") for field in ("given","family")).strip()
                 for a in row.get("author",[]) if a.get("family")],
        journal=first(row.get("container-title")),issn=row.get("ISSN") or [],publisher=row.get("publisher") or "",
        publication_date=published,article_type=article_type(types,abstract,title),source_types=types,
        citation_count=row.get("is-referenced-by-count"),license=license_url,retracted=True if is_retracted else None)

def search(client,req):
    cursor="*"
    remaining=req.candidate_limit
    dates=req.date_range
    while remaining>0:
        size=min(remaining,80)
        response=client.json(NAME,URL,{"query.bibliographic":req.query_text,
          "filter":f"from-pub-date:{dates['start']},until-pub-date:{dates['end']}","rows":size,"cursor":cursor})["message"]
        rows=response.get("items") or []
        client.hits[NAME]=response.get("total-results")
        for row in rows[:remaining]: yield parse(row,client.retrieved_at)
        remaining-=len(rows)
        nxt=response.get("next-cursor")
        if len(rows)<size or not nxt or nxt==cursor: break
        cursor=nxt

def lookup(client,doi):
    normalized=normalize_doi(doi)
    if not normalized: raise ValueError("Crossref lookup requires DOI")
    return parse(client.json(NAME,f"{URL}/{quote(normalized,safe='')}")["message"],client.retrieved_at)
