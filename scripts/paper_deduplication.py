"""Consolidate exact bibliographic identities and retain every source record."""
from __future__ import annotations

from dataclasses import replace
from difflib import SequenceMatcher

from journal_registry import key
from records import stable_id
from vor_audit import normalize_doi

IDS=("doi","pmid","pmcid","openalex_id")
PRIORITY={"pubmed":0,"europe_pmc":1,"crossref":2,"openalex":3}


def compatible(left, right):
    for axis in IDS:
        if any(getattr(left, axis) and getattr(item,axis) and getattr(left,axis)!=getattr(item,axis)
               for item in right):
            return False
    return all(left.version_kind=="unknown" or item.version_kind in {"unknown",left.version_kind}
               for item in right)


def consolidate(group):
    rows=sorted(group,key=lambda x: (PRIORITY.get(x.source_database,99), x.source_id))
    best=rows[0].as_dict()
    for axis in (*IDS,"journal","publisher","license","publication_date","full_text_url","title","authors"):
        best[axis]=next((getattr(x,axis) for x in rows if getattr(x,axis)),None)
    best["abstract"]=max((row.abstract for row in rows),key=len,default="")
    best["issn"]=list(dict.fromkeys(code for row in rows for code in row.issn))
    best["mesh"]=list(dict.fromkeys(code for row in rows for code in row.mesh))
    declared={row.article_type for row in rows}-{ "unknown","journal_article"}
    best["article_type"]=min(declared,key=lambda kind: (kind=="research_article",kind)) if declared else (
        "journal_article" if any(row.article_type=="journal_article" for row in rows) else "unknown")
    best["type_conflict"]=len(declared)>1
    best["retracted"]=True if any(x.retracted is True for x in rows) else (
        False if any(x.retracted is False for x in rows) else None)
    access={row.oa_status for row in rows}
    best["oa_status"]=next((value for value in ("gold","diamond","hybrid","green","bronze","open","closed")
                            if value in access),"unknown")
    best["full_text_available"]=True if any(x.full_text_available is True for x in rows) else None
    best["citation_count"]=next((row.citation_count for row in rows if row.citation_count is not None),None)
    best["version_kind"]=next((row.version_kind for row in rows if row.version_kind!="unknown"),"unknown")
    best["source_records"]=[row.as_dict() for row in rows]
    best["paper_id"]=stable_id("paper",*(best[k] for k in IDS),best["version_kind"],
                               rows[0].source_id if not any(best[k] for k in IDS) else None)
    best["identity_conflict"]=False
    best["review_candidates"]=[]
    return best


def deduplicate(records):
    records=[replace(row,doi=normalize_doi(row.doi)) for row in records]
    groups=[]
    conflicts=[]
    by_evidence={}
    for record in sorted(records,key=lambda x:(not bool(x.doi),-sum(bool(getattr(x,a)) for a in IDS),
                                               PRIORITY.get(x.source_database,99),x.source_id)):
        hit_sets=[by_evidence.get((axis,getattr(record,axis)),set()) for axis in IDS if getattr(record,axis)]
        hits=set().union(*hit_sets)
        # A bridge that points at competing known identities is kept separate.
        matching=[n for n in sorted(hits) if compatible(record,groups[n])]
        chosen=None
        combined=[row for i in matching for row in groups[i]]
        if matching and len(matching)==len(hits) and all(compatible(row,combined) for row in combined):
            chosen=matching[0]
            for index in matching[1:]:
                for old in groups[index]:
                    for axis in IDS:
                        if value:=getattr(old,axis):
                            slots=by_evidence[(axis,value)]
                            slots.discard(index)
                            slots.add(chosen)
                groups[chosen].extend(groups[index])
                groups[index]=[]
                for conflict in conflicts:
                    if index in conflict:
                        conflict.remove(index)
                        conflict.add(chosen)
        if chosen is None:
            chosen=len(groups)
            groups.append([])
            if hits: conflicts.append({chosen,*hits})
        groups[chosen].append(record)
        for axis in IDS:
            if value:=getattr(record,axis):
                by_evidence.setdefault((axis,value),set()).add(chosen)
    flag=set().union(*conflicts) if conflicts else set()
    output=[]
    for index,group in enumerate(groups):
        if group:
            item=consolidate(group)
            item["identity_conflict"]=index in flag
            output.append(item)
    candidates={}
    for paper in output:
        year=(paper["publication_date"] or "")[:4]
        authors=paper["authors"] or []
        author=key(authors[0]).split()[-1:] if authors else []
        title=key(paper["title"] or "")
        if not year or not author or not title: continue
        for old in candidates.setdefault((year,*author),[]):
            oldtitle=key(old["title"] or "")
            if SequenceMatcher(None,title,oldtitle).ratio()>=.93:
                paper["review_candidates"].append(old["paper_id"])
                old["review_candidates"].append(paper["paper_id"])
        candidates[(year,*author)].append(paper)
    return output
