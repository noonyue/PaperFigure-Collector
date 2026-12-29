"""Europe PMC REST full bibliographic records."""
from search_providers.common import PaperRecord,article_type,boolean_query,clean,identifier,normalize_doi

NAME="europe_pmc"
URL="https://www.ebi.ac.uk/europepmc/webservices/rest/search"

def parse(row,when):
    info=row.get("journalInfo") or {}
    journal=info.get("journal") or {}
    types=(row.get("pubTypeList") or {}).get("pubType") or []
    if isinstance(types,str): types=[types]
    abstract=clean(row.get("abstractText"))
    pmc=identifier(row.get("pmcid"),r"PMC\d+")
    raw_authors=(row.get("authorList") or {}).get("author",[])
    locations=(row.get("fullTextUrlList") or {}).get("fullTextUrl",[])
    access=next((x.get("url") for x in locations if x.get("availabilityCode")=="OA" and x.get("url")),None)
    if not access and pmc:
        access=f"https://pmc.ncbi.nlm.nih.gov/articles/{pmc}/"
    return PaperRecord(NAME,f"{row.get('source')}:{row['id']}",clean(row.get("title")),when,
        doi=normalize_doi(row.get("doi")),pmid=identifier(row.get("pmid") or (
            row["id"] if row.get("source")=="MED" else None),r"\d+"),pmcid=pmc,abstract=abstract,
        authors=[a["fullName"] for a in raw_authors if a.get("fullName")],
        journal=journal.get("title") or row.get("journalTitle") or "",
        issn=list(dict.fromkeys(x for x in (journal.get("issn"),journal.get("essn")) if x)),
        publication_date=row.get("firstPublicationDate") or row.get("pubYear"),
        article_type=article_type(types,abstract,row.get("title") or ""),source_types=types,
        citation_count=row.get("citedByCount"),oa_status={"Y":"open","N":"closed"}.get(row.get("isOpenAccess"),"unknown"),
        full_text_available=bool(pmc or access) if pmc or access or row.get("inPMC")=="N" else None,
        license=row.get("license"),full_text_url=access,
        retracted=(True if any("retract" in x.casefold() for x in types) else None),
        version_kind="unknown")

def search(client,req):
    cursor="*"
    remaining=req.candidate_limit
    dates=req.date_range
    terms=boolean_query(req,"europe_pmc")+f" AND FIRST_PDATE:[{dates['start']} TO {dates['end']}]"
    while remaining>0:
        response=client.json(NAME,URL,{"query":terms,"resultType":"core","format":"json",
                                       "pageSize":min(remaining,100),"cursorMark":cursor})
        client.hits[NAME]=response.get("hitCount")
        rows=(response.get("resultList") or {}).get("result",[])
        for row in rows[:remaining]: yield parse(row,client.retrieved_at)
        remaining-=len(rows)
        nxt=response.get("nextCursorMark")
        if not rows or not nxt or nxt==cursor: break
        cursor=nxt
