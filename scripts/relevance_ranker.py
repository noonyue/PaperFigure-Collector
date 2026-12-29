"""Explain lexical relevance across title, abstract and controlled vocabulary."""
from __future__ import annotations

import re
import unicodedata


def normalize(text: str) -> str:
    return " ".join(re.findall(r"\w+",unicodedata.normalize("NFKC",text or "").casefold()))


def contains(term, text):
    value=normalize(term)
    if not value: return False
    if re.search(r"[\u4e00-\u9fff]",value): return value in text
    return f" {value} " in f" {text} "


def rank(paper,request,journal_match):
    title=normalize(paper.get("title"))
    abstract=normalize(" ".join([paper.get("abstract") or "",*(paper.get("mesh") or [])]))
    title_hits=[]
    abstract_hits=[]
    for term,words in zip(request.include_terms,request.groups):
        if any(contains(word,title) for word in words): title_hits.append(term)
        if any(contains(word,abstract) for word in words): abstract_hits.append(term)
    count=len(request.groups)
    coverage=len(set(title_hits)|set(abstract_hits))
    score=round((.65*coverage+.35*len(title_hits))/count,4)
    explanation={"title_matches":title_hits,"abstract_or_mesh_matches":abstract_hits,
                 "coverage":f"{coverage}/{count}","journal_match":journal_match,
                 "year":(paper.get("publication_date") or "")[:4] or None,
                 "citation_count":paper.get("citation_count")}
    return score,explanation
