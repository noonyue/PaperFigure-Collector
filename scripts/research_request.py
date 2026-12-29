"""Validate YAML requests and translate common Chinese or English search instructions."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

import yaml

from journal_registry import CONFIG, JournalRegistry
from records import CATEGORIES

VOCAB = {
    "mitochondrial dynamics": ("线粒体动态", "线粒体动力学", "mitochondrial dynamics",
                             "mitochondrial fission", "mitochondrial fusion"),
    "mitochondrial fission": ("线粒体分裂", "mitochondrial fission", "mitochondrial division"),
    "mitochondrial fusion": ("线粒体融合", "mitochondrial fusion"),
    "neuronal stress": ("神经细胞应激", "神经元应激", "神经应激", "neuronal stress",
                        "oxidative stress", "ischemia", "neuronal injury"),
    "neuronal recovery": ("功能恢复", "应激恢复", "神经再生", "neuronal recovery",
                          "functional recovery", "neuroprotection", "neuronal regeneration"),
    "sleep deprivation": ("睡眠剥夺", "睡眠不足", "sleep deprivation", "sleep loss"),
    "circadian rhythm": ("昼夜节律", "生物钟", "circadian rhythm", "circadian clock"),
    "cardiac magnetic resonance": ("心脏磁共振", "心脏核磁", "cardiac magnetic resonance", "cardiac MRI", "CMR"),
    "heart failure": ("心力衰竭", "心衰", "heart failure", "cardiomyopathy"),
    "neuroinflammation": ("神经炎症", "neuroinflammation", "neuroimmune inflammation"),
    "microglia": ("小胶质细胞", "microglia", "microglial"),
    "mitochondria": ("线粒体", "mitochondria", "mitochondrial"),
    "neuron": ("神经元", "神经细胞", "neuron", "neuronal", "neurons"),
}
PROVIDER_NAMES = {"openalex", "europe_pmc", "pubmed", "crossref"}

@dataclass(frozen=True)
class ResearchRequest:
    research_topic: str
    include_terms: list[str]
    exclude_terms: list[str]
    synonyms: dict[str, list[str]]
    date_range: dict[str, str]
    journals: list[str]
    journal_match_mode: str
    publishers: list[str]
    article_types: list[str]
    max_papers: int
    relevance_threshold: float
    access_mode: str
    include_retracted: bool
    allow_author_manuscript: bool
    figure_categories: list[str]
    include_supplementary: bool
    allow_journal_expansion: bool
    exclude_journals: list[str]
    openalex_mode: str
    providers: list[str]
    candidate_limit: int
    assumptions: list[str] = field(default_factory=list)

    def as_dict(self):
        return asdict(self)

    @property
    def groups(self):
        return [list(dict.fromkeys([term, *self.synonyms.get(term, [])])) for term in self.include_terms]

    @property
    def query_text(self):
        return " ".join(self.include_terms)


def recent(years: int, today: date):
    if not 1 <= years <= 100:
        raise ValueError("Search time window must be 1–100 years")
    try:
        start=today.replace(year=today.year-years)
    except ValueError:
        start=today.replace(year=today.year-years,day=28)
    return {"start": start.isoformat(), "end": today.isoformat()}


def parse_prompt(prompt: str, registry: JournalRegistry, today: date) -> dict:
    text = prompt.strip()
    journal_clause = re.search(r"(?:优先|限定|仅限|期刊(?:名单)?\s*[:：]|\bprefer(?:red)?\b|\bonly in\b|\blimited to\b|\bjournals?\s*:)\s*([^;；。\n]+)",text,re.I)
    phrase = journal_clause[1].casefold() if journal_clause else ""
    topic = re.split(r"[,，。;；]\s*(?:优先|仅|只|最多|排除|不包括|prefer|only|max|exclud)|[\n;；]", text, maxsplit=1, flags=re.I)[0]
    topic = re.sub(r"^(?:请|帮我)?(?:检索|查找|寻找)?(?:近|过去)[一二两三四五六七八九十\d]+\s*年(?:内|的)?", "", topic).strip()
    topic = re.sub(r"^\s*(?:find|search(?: for)?)(?:\s+(?:papers?|studies)\s+(?:on|about))?\s+", "", topic, flags=re.I)
    topic = re.split(r"\s+(?:in the (?:past|last)|prefer|only in|maximum|max|exclude)\b", topic, maxsplit=1, flags=re.I)[0].strip()
    negative = re.search(r"(?:排除|不包括|exclud(?:e|ing))\s*[:：]?\s*([^;；。]+)", text, re.I)
    excludes = [x.strip() for x in re.split(r"[,，、]|\band\b", negative[1]) if x.strip()] if negative else []
    topic = re.split(r"\s*(?:排除|不包括)\s*[:：]?", topic, maxsplit=1)[0].strip()
    located, spans = [], []
    folded = topic.casefold()
    for concept, words in VOCAB.items():
        candidates = [m.span() for value in words for m in re.finditer(
            re.escape(value.casefold()) if re.search(r"[\u4e00-\u9fff]", value) else
            r"(?<![\w])"+re.escape(value.casefold())+r"(?![\w])", folded)]
        hit = next((span for span in candidates if not any(span[0]<b and span[1]>a for a,b in spans)), None)
        if hit:
            located.append((hit[0], concept))
            spans.append(hit)
    terms = [concept for _, concept in sorted(located)]
    if not terms:
        topic = re.sub(r"^(?:请|帮我)?(?:检索|查找|寻找)", "", topic).strip()
        topic = re.sub(r"(?:相关的)?(?:原创)?(?:研究论文|论文|研究)$", "", topic).strip()
        terms = [topic] if topic else []
    journals = []
    for label in sorted(registry.entries, key=len, reverse=True):
        pattern = r"(?<![A-Za-z])"+re.escape(label.casefold())+r"(?![A-Za-z])"
        if re.search(pattern, phrase):
            journals.append(label)
            phrase = re.sub(pattern, " ", phrase)
    if re.search(r"系列|\bfamil(?:y|ies)\b|\bseries\b", text, re.I):
        masks = {"Nature", "Cell", "Science"} & set(journals)
        journals = ["series:"+name if name in masks else name for name in journals]
    specified = re.search(r"(?:期刊(?:名单)?|journals?)\s*[:：]\s*([^;；。\n]+)",text,re.I)
    if specified:
        journals = [s.strip() for s in re.split(r"[,，、|]", specified[1]) if s.strip()]
    elif not journals and re.search(r"仅限期刊|指定期刊|only in (?:the )?journal|limited to",text,re.I):
        raise ValueError("Specify journal names explicitly using journals: or YAML")
    result = {"research_topic": topic or text, "include_terms": terms, "journals": journals,
              "exclude_terms": excludes, "assumptions": ["Deterministic bilingual glossary applied to recognized phrases"]}
    count = re.search(r"(?:最多|不超过|max(?:imum)?(?: of)?|up to)\s*([0-9]+)",text,re.I)
    if count:
        result["max_papers"] = int(count[1])
    window = re.search(r"(?:近|过去|past |last )\s*([0-9一二两三四五六七八九十]+)\s*(?:年|years?)",text,re.I)
    year_bounds = re.search(r"\b(20\d{2})\s*(?:-|–|至|到|to)\s*(20\d{2})\b",text,re.I)
    if year_bounds:
        result["date_range"] = {"start": year_bounds[1]+"-01-01", "end": year_bounds[2]+"-12-31"}
    elif window:
        cn = dict(zip("一二三四五六七八九十",range(1,11))) | {"两":2}
        years = int(window[1]) if window[1].isdigit() else cn.get(window[1])
        if years is None:
            raise ValueError("Use an Arabic numeral for this time window")
        result["date_range"] = recent(years,today)
    if re.search(r"仅开放|只要开放|open access only|only open access",text,re.I):
        result["access_mode"] = "open_access"
    return result


def make_request(values: dict, *, today: date | None = None) -> ResearchRequest:
    today = today or date.today()
    defaults = yaml.safe_load((CONFIG/"defaults.yaml").read_text(encoding="utf8"))
    supplied = dict(values)
    allowed = set(ResearchRequest.__dataclass_fields__)
    if set(supplied)-allowed:
        raise ValueError("Unknown request fields: "+", ".join(sorted(set(supplied)-allowed)))
    data = {**defaults,**supplied}
    data.setdefault("synonyms", {})
    data.setdefault("include_terms", [])
    data.setdefault("exclude_terms", [])
    data.setdefault("journals", [])
    data.setdefault("assumptions", [])
    assumptions = data["assumptions"]
    if not isinstance(assumptions,list) or any(not isinstance(x,str) for x in assumptions):
        raise ValueError("assumptions must be a list of text")
    if "date_range" not in data:
        data["date_range"] = recent(5,today)
        data["assumptions"] = [*assumptions, "No date supplied; used the most recent five years"]
    if not isinstance(data.get("research_topic"),str) or not data["research_topic"].strip():
        raise ValueError("research_topic is required")
    for name in ("include_terms","exclude_terms","journals","publishers","article_types",
                 "figure_categories","exclude_journals","providers"):
        sequence=data[name]
        if not isinstance(sequence,list) or any(not isinstance(x,str) or not x.strip() for x in sequence):
            raise ValueError(f"{name} must be a list of nonempty text")
        data[name]=list(dict.fromkeys(x.strip() for x in sequence))
    if not data["include_terms"]:
        data["include_terms"]=[data["research_topic"]]
    if len(data["include_terms"])>16 or any(len(x)>180 for x in data["include_terms"]):
        raise ValueError("Search terms must contain at most 16 concepts of 180 characters")
    synonyms = data["synonyms"]
    if not isinstance(synonyms,dict) or any(not isinstance(k,str) or not isinstance(v,list) or
            any(not isinstance(x,str) or not x.strip() for x in v) for k,v in synonyms.items()):
        raise ValueError("synonyms must map terms to lists of text")
    data["synonyms"] = {key:list(dict.fromkeys([*(x for x in VOCAB.get(key,()) if x.isascii()),*synonyms.get(key,[]) ]))
                        for key in data["include_terms"]}
    dates=data["date_range"]
    if not isinstance(dates,dict) or set(dates)!={"start","end"}:
        raise ValueError("date_range needs start and end")
    start,end=(date.fromisoformat(str(dates[k])) for k in ("start","end"))
    if start>end: raise ValueError("date_range is reversed")
    data["date_range"]={"start":start.isoformat(),"end":end.isoformat()}
    for name in ("include_retracted","allow_author_manuscript","include_supplementary","allow_journal_expansion"):
        if type(data[name]) is not bool: raise ValueError(f"{name} must be boolean")
    for name,limit in (("max_papers",500),("candidate_limit",1000)):
        if type(data[name]) is not int or not 1<=data[name]<=limit: raise ValueError(f"Invalid {name}")
    if type(data["relevance_threshold"]) not in (int,float) or not 0<=data["relevance_threshold"]<=1:
        raise ValueError("Invalid relevance_threshold")
    for key,options in (("journal_match_mode",{"strict","prefer"}),("access_mode",{"any","open_access","full_text"}),
                        ("openalex_mode",{"keyword","semantic"})):
        if data[key] not in options: raise ValueError(f"Invalid {key}")
    if (set(data["figure_categories"])-set(CATEGORIES) or not data["providers"] or
            set(data["providers"])-PROVIDER_NAMES or not data["article_types"]):
        raise ValueError("Unsupported category, article type list, or provider")
    if "supplementary" in data["figure_categories"] and not data["include_supplementary"]:
        raise ValueError("The supplementary category requires include_supplementary: true")
    if data["include_supplementary"] and "supplementary" not in data["figure_categories"]:
        data["figure_categories"].append("supplementary")
    for selection in (data["journals"],data["exclude_journals"]):
        JournalRegistry().expand(selection)
    return ResearchRequest(**data)


def load_request(path: Path, *, today: date | None = None) -> ResearchRequest:
    data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    if isinstance(data,str): return from_prompt(data,today=today)
    if not isinstance(data,dict): raise ValueError("Expected a YAML mapping or prompt")
    if "prompt" in data:
        data=dict(data)
        prompt=data.pop("prompt")
        if not isinstance(prompt,str): raise ValueError("prompt must be text")
        data={**parse_prompt(prompt,JournalRegistry(),today or date.today()),**data}
    return make_request(data,today=today)


def from_prompt(prompt: str, *, today: date | None = None) -> ResearchRequest:
    today=today or date.today()
    return make_request(parse_prompt(prompt,JournalRegistry(),today),today=today)
