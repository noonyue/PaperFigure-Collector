"""CSV and JSON artifacts for screening and acquisition input."""
from __future__ import annotations

import csv
import json

from records import write_json

FIELDS=("paper_id","doi","pmid","pmcid","title","authors","canonical_journal","issn","publisher",
        "publication_date","article_type","version_kind","oa_status","license","citation_count",
        "screening_status","exclusion_reason","relevance_score","ranking_explanation","source_database",
        "retrieved_at","impact_factor","journal_quartile")


def spreadsheet(value):
    if value is None: return ""
    if isinstance(value,(list,dict)): return json.dumps(value,ensure_ascii=False)
    rendered=str(value)
    if isinstance(value,str) and rendered.lstrip().startswith(("=","+","-","@")):
        return "'"+rendered
    return rendered


def save_screening(folder, decisions):
    included=[row for row in decisions if row["screening_status"]=="included"]
    write_json(folder/"papers.json", {"papers":included})
    for filename, rows in (("papers.csv",included),("screening.csv",decisions)):
        with (folder/filename).open("w",encoding="utf-8-sig",newline="") as stream:
            writer=csv.DictWriter(stream,FIELDS)
            writer.writeheader()
            writer.writerows({key:spreadsheet(row.get(key)) for key in FIELDS} for row in rows)
    from bilingual_reports import companions
    write_json(folder/"screening.bilingual.json", {"papers":companions(decisions)})
    return included
