"""NCBI PubMed ESearch, ESummary and EFetch."""
from search_providers.common import PaperRecord,article_type,boolean_query,clean,identifier,normalize_doi,xml

NAME="pubmed"
BASE="https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"

def parsed(doc,summaries,when):
    for node in doc.findall("PubmedArticle"):
        citation=node.find("MedlineCitation")
        if citation is None: continue
        pmid=citation.findtext("PMID")
        details=citation.find("Article")
        if not pmid or details is None: continue
        summary=summaries.get(pmid) or {}
        ids={v.get("IdType"):v.text for v in node.findall("PubmedData/ArticleIdList/ArticleId")}
        ids.update({x["idtype"]:x["value"] for x in summary.get("articleids",[]) if x["idtype"] not in ids})
        types=[x.text or "" for x in details.findall("PublicationTypeList/PublicationType")]
        abstract=" ".join((f"{x.get('Label')}: " if x.get("Label") else "")+"".join(x.itertext())
                          for x in details.findall("Abstract/AbstractText"))
        title=details.find("ArticleTitle")
        title="".join(title.itertext()) if title is not None else summary.get("title","")
        journal=details.find("Journal")
        date=details.find("ArticleDate")
        if date is None: date=details.find("Journal/JournalIssue/PubDate")
        published=None
        if date is not None:
            date_year,date_month,date_day=(date.findtext(k) for k in ("Year","Month","Day"))
            if date_year:
                from datetime import datetime
                if date_month and not date_month.isdigit():
                    try: date_month=str(datetime.strptime(date_month[:3],"%b").month)
                    except ValueError: date_month=None
                published="-".join([date_year]+([date_month.zfill(2)] if date_month else [])+
                                   ([date_day.zfill(2)] if date_month and date_day and date_day.isdigit() else []))
            elif medline:=date.findtext("MedlineDate"): published=medline[:4]
        authors=[]
        for author in details.findall("AuthorList/Author"):
            label=author.findtext("CollectiveName") or " ".join(
                x for x in (author.findtext("ForeName"),author.findtext("LastName")) if x)
            if label: authors.append(label)
        pmc=identifier(ids.get("pmc"),r"PMC\d+")
        retracted=any("retract" in x.casefold() for x in types) or any(
            x.get("RefType") in {"RetractionIn","RetractionOf","ExpressionOfConcernIn"}
            for x in citation.findall("CommentsCorrectionsList/CommentsCorrections"))
        yield PaperRecord(NAME,pmid,clean(title),when,doi=normalize_doi(ids.get("doi")),pmid=pmid,pmcid=pmc,
            abstract=clean(abstract),authors=authors,journal=journal.findtext("Title","") if journal is not None else "",
            issn=list(dict.fromkeys(x for x in (details.findtext("Journal/ISSN"),summary.get("issn"),summary.get("essn")) if x)),
            publication_date=published,article_type=article_type(types,abstract,title),source_types=types,
            full_text_url=f"https://pmc.ncbi.nlm.nih.gov/articles/{pmc}/" if pmc else None,
            full_text_available=True if pmc else None,retracted=retracted,
            mesh=[x.text for x in citation.findall("MeshHeadingList/MeshHeading/DescriptorName") if x.text])

def search(client,req):
    offset=0
    d=req.date_range
    terms=boolean_query(req,"pubmed")+ f' AND ("{d["start"].replace("-","/")}"[DP] : "{d["end"].replace("-","/")}"[DP])'
    while offset<req.candidate_limit:
        size=min(50,req.candidate_limit-offset)
        result=client.json(NAME,BASE+"esearch.fcgi",{"db":"pubmed","term":terms,"retmode":"json","retmax":size,
                                                   "retstart":offset,"sort":"relevance"})["esearchresult"]
        count=int(result["count"])
        client.hits[NAME]=count
        ids=result.get("idlist") or []
        if not ids: break
        params={"db":"pubmed","id":",".join(ids)}
        # ESummary enriches identifiers/ISSNs. EFetch is sufficient if the summary call is unavailable.
        from search_providers.common import ProviderError
        try: summary=client.json(NAME,BASE+"esummary.fcgi",{**params,"retmode":"json"}).get("result",{})
        except ProviderError: summary={}
        doc=xml(client.get(NAME,BASE+"efetch.fcgi",{**params,"retmode":"xml"}))
        yield from parsed(doc,summary,client.retrieved_at)
        offset+=len(ids)
        if offset>=count: break
