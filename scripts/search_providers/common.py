"""Shared transport, bibliographic records and query construction."""
from __future__ import annotations

import base64
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import os
import re
import time

import requests
from lxml import etree
from html import unescape
from journal_registry import JournalRegistry

from records import read_json, write_json
from vor_audit import normalize_doi

DB_ENV = {"openalex": "OPENALEX_API_KEY", "pubmed": "NCBI_API_KEY"}


def timestamp():
    return datetime.now(timezone.utc).isoformat()


@dataclass(slots=True)
class PaperRecord:
    source_database: str
    source_id: str
    title: str
    retrieved_at: str
    doi: str | None = None
    pmid: str | None = None
    pmcid: str | None = None
    openalex_id: str | None = None
    abstract: str = ""
    authors: list[str] = field(default_factory=list)
    journal: str = ""
    issn: list[str] = field(default_factory=list)
    publisher: str = ""
    publication_date: str | None = None
    article_type: str = "unknown"
    source_types: list[str] = field(default_factory=list)
    citation_count: int | None = None
    oa_status: str = "unknown"
    license: str | None = None
    full_text_url: str | None = None
    full_text_available: bool | None = None
    retracted: bool | None = None
    version_kind: str = "unknown"
    mesh: list[str] = field(default_factory=list)

    def as_dict(self):
        return asdict(self)


def identifier(value, pattern):
    if not value: return None
    candidate=str(value).rstrip("/").rsplit("/",1)[-1].upper()
    return candidate if re.fullmatch(pattern,candidate) else None


def clean(value):
    if not isinstance(value,str): return ""
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", value)).split())


def xml(raw):
    return etree.fromstring(raw,etree.XMLParser(resolve_entities=False,no_network=True,load_dtd=False))


def article_type(types: list[str], abstract: str = "", title: str = "") -> str:
    kind=" ".join(types).casefold().replace("-", " ")
    if "retraction of publication" in kind or kind.strip()=="retraction": return "retraction"
    if any(x in kind for x in ("erratum","correction","expression of concern")) or re.match(
            r"^(?:author |publisher )?correction\s*[:—]",title,re.I): return "correction"
    if re.search(r"\b(?:this review|we review the)\b",abstract[:300],re.I) or any(x in kind for x in ("review","meta analysis","systematic review")) or re.search(r"\b(?:systematic review|meta-analysis)\b",title,re.I): return "review"
    if "case reports" in kind or "case report" in kind: return "case_report"
    if any(x in kind for x in ("editorial","comment","letter","news","perspective","protocol")): return "editorial"
    if any(x in kind for x in ("preprint","posted content")): return "preprint"
    if any(x in kind for x in ("research article","original article","clinical trial","observational study",
                               "comparative study","evaluation study","validation study")): return "research_article"
    if "journal article" in kind or kind.strip()=="article":
        if re.search(r"\b(?:we (?:report|show|found|used|investigated|examined|assessed|demonstrate|performed|"
                     r"identified|developed|tested|compared|analy[sz]ed|present|observed|evaluated)|"
                     r"methods\s*:|results\s*:|our results|this study (?:investigated|examined|evaluated))\b",abstract,re.I):
            return "research_article"
        return "journal_article"
    return "unknown"


def boolean_query(request, field=None):
    groups=[]
    for terms in request.groups:
        quoted=[f'"{x.replace(chr(34), "")}"' for x in terms[:8]]
        if field=="europe_pmc":
            quoted=["TITLE_ABS:"+x for x in quoted]
        elif field=="pubmed":
            quoted=[x+"[Title/Abstract]" for x in quoted]
        groups.append("("+ " OR ".join(quoted)+")")
    if field in {"europe_pmc","pubmed"} and request.journals and not (
            request.journal_match_mode=="prefer" and request.allow_journal_expansion):
        registry=JournalRegistry()
        names=sorted(registry.expand(request.journals))
        selectors=[]
        for name in names:
            options=[name,*registry.entries.get(name,{}).get("aliases",[])]
            for item in options:
                term='"'+item.replace(chr(34),"")+'"'
                selectors.append("JOURNAL:"+term if field=="europe_pmc" else term+"[Journal]")
        groups.append("("+" OR ".join(selectors)+")")
    return " AND ".join(groups)


class ProviderError(RuntimeError):
    pass


class Client:
    """Cache each successful response, with bounded retries and scrubbed logs."""
    def __init__(self, cache: Path, *, refresh=False, session=None, pause=time.sleep):
        self.cache=cache
        cache.mkdir(parents=True,exist_ok=True)
        self.refresh=refresh
        self.session=session or requests.Session()
        self.session.headers.update({"User-Agent":"PaperFigure-Collector/0.4 (literature discovery)"})
        self.events=[]
        self.hits={}
        self.last={}
        self.pause=pause
        self.retrieved_at=timestamp()

    def get(self, provider, url, params=None):
        public=dict(params or {})
        key=os.environ.get(DB_ENV.get(provider,""),"").strip() if provider in DB_ENV else ""
        contact=os.environ.get("PFC_CONTACT_EMAIL","").strip()
        headers={"Authorization":f"Bearer {key}"} if key and provider=="openalex" else {}
        query=public.copy()
        if key and provider=="pubmed": query["api_key"]=key
        if contact and provider in {"crossref","pubmed"}:
            query["mailto" if provider=="crossref" else "email"]=contact
        path=self.cache/(sha256(json.dumps([url,public],sort_keys=True).encode()).hexdigest()+".json")
        event={"provider":provider,"endpoint":url,"params":public}
        if not self.refresh and path.is_file() and time.time()-path.stat().st_mtime < 7*86400:
            try:
                cache=read_json(path)
                raw=base64.b64decode(cache["payload"],validate=True)
                self.retrieved_at=cache["retrieved_at"]
                self.events.append({**event,"status":"cache","at":timestamp()})
                return raw
            except (OSError,ValueError,KeyError,TypeError):
                pass
        interval=1.05 if provider=="openalex" else .38 if provider=="pubmed" else .22
        for attempt in range(3):
            waited=interval-(time.monotonic()-self.last.get(provider,-100))
            if waited>0: self.pause(waited)
            self.last[provider]=time.monotonic()
            try:
                response=self.session.get(url,params=query,headers=headers,timeout=(6,18),allow_redirects=False)
                status=response.status_code
            except requests.RequestException as err:
                status=type(err).__name__
                response=None
            self.events.append({**event,"status":status,"attempt":attempt+1,"at":timestamp()})
            if status==200:
                raw=response.content
                if len(raw)>32*1024**2:
                    raise ProviderError(f"{provider}: response size limit exceeded")
                for secret in (key,contact):
                    if len(secret)>4: raw=raw.replace(secret.encode(),b"[redacted]")
                self.retrieved_at=timestamp()
                write_json(path,{"retrieved_at":self.retrieved_at,"payload":base64.b64encode(raw).decode()})
                return raw
            retryable = status in (429,500,502,503,504,"ConnectTimeout","ReadTimeout","ConnectionError")
            if not retryable or attempt==2: break
            retry=response.headers.get("Retry-After","") if response is not None else ""
            if retry.isdigit() and int(retry)>15: break
            self.pause(int(retry) if retry.isdigit() else min(2**attempt,5))
        raise ProviderError(f"{provider}: {status}")

    def json(self,provider,url,params=None):
        return json.loads(self.get(provider,url,params))
