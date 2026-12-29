from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from PIL import Image

import research_pipeline as pipeline
from records import read_json,write_json
from research_request import make_request
from screening_report import spreadsheet
from search_providers import europe_pmc,pubmed
from search_providers.common import PaperRecord,ProviderError


def request():
    return make_request({"research_topic":"Sleep","include_terms":["sleep deprivation"],"providers":["europe_pmc","pubmed"],
                         "date_range":{"start":"2024-01-01","end":"2026-11-17"},"journals":["Nature"],
                         "figure_categories":["main"]})


def paper(suffix):
    return PaperRecord("pubmed",suffix,f"Sleep deprivation paper {suffix}","2026-11-17T00:00:00Z",
                       doi=f"10.1234/paper{suffix}",pmid=suffix,abstract="Sleep deprivation experiment.",
                       authors=[f"Author {suffix}"],journal="Nature",issn=["0028-0836"],
                       publication_date="2025-05-01",article_type="research_article",oa_status="open")


def test_provider_failure_isolated_and_search_never_calls_collector(tmp_path,monkeypatch):
    def failure(*args):
        raise ProviderError("europe_pmc: 429")
    monkeypatch.setattr(europe_pmc,"search",failure)
    monkeypatch.setattr(pubmed,"search",lambda *_: iter([paper("1")]))
    monkeypatch.setattr(pipeline,"collect_open_archive",lambda *_: (_ for _ in ()).throw(AssertionError()))
    result=pipeline.search_run(request(),tmp_path)
    assert len(result)==1
    log=read_json(tmp_path/"search_log.json")
    assert log["providers"]["europe_pmc"]["error"]=="europe_pmc: 429"
    assert log["providers"]["pubmed"]["records"]==1
    assert not (tmp_path/"collections").exists()


def test_collection_resume_reuses_success_and_shows_failed_paper(tmp_path,monkeypatch):
    monkeypatch.setattr(europe_pmc,"search",lambda *_: iter([paper("1"),paper("2")]))
    monkeypatch.setattr(pubmed,"search",lambda *_: iter([]))
    pipeline.search_run(request(),tmp_path)
    items=pipeline.screen_run(tmp_path)
    assert len(items)==2
    calls=[]
    def collector(_session,item,base,req):
        calls.append(item["doi"])
        if item["doi"].endswith("2") and calls.count(item["doi"])==1:
            raise PermissionError("No authorized archive")
        base.mkdir(parents=True)
        file=base/"figure.png"
        Image.new("RGB",(8,8)).save(file)
        pmcid="PMC100"+item["pmid"]
        manifest={"metadata":{"doi":item["doi"],"pmcid":pmcid,"selected_version":pmcid+".1",
                              "source_version":"published_in_pmc"},
                  "figures":[{"id":"f1","label":"Figure 1","category":"main","caption":"Real path exercised",
                    "status":"downloaded","images":[{"file":file.name,"status":"downloaded",
                             "sha256":sha256(file.read_bytes()).hexdigest()}]}],"errors":[]}
        write_json(base/"manifest.json",manifest)
        return base,{"downloaded_media_files":1,"complete":True}
    first=pipeline.collect_run(tmp_path,yes=True,collector=collector)
    assert first["gallery_stats"]["versions"]==2
    assert first["gallery_stats"]["downloaded"]==1
    data=read_json(tmp_path/"gallery"/"gallery_data.json")
    assert any(x["collection_reason"]=="No authorized archive" for x in data["articles"])
    second=pipeline.collect_run(tmp_path,yes=True,collector=collector)
    assert second["gallery"]=="gallery-2\\index.html" or second["gallery"]=="gallery-2/index.html"
    assert second["gallery_stats"]["downloaded"]==2
    assert calls.count("10.1234/paper1")==1 and calls.count("10.1234/paper2")==2
    assert (tmp_path/"gallery"/"index.html").is_file()


def test_dry_search_and_report_prevents_formula(tmp_path):
    result=pipeline.search_run(request(),tmp_path,dry=True)
    assert result==[]
    assert read_json(tmp_path/"search_plan.json")["mode"]=="dry_run"
    assert not (tmp_path/"search_log.json").exists()
    assert spreadsheet("=1+1")=="'=1+1"


def test_no_unique_pmc_lookup_is_logged_and_collection_continues(tmp_path, monkeypatch):
    monkeypatch.setattr(europe_pmc, "search", lambda *_: iter([paper("1"), paper("2")]))
    monkeypatch.setattr(pubmed, "search", lambda *_: iter([]))
    pipeline.search_run(request(), tmp_path)
    pipeline.screen_run(tmp_path)
    calls = []
    def collector(_session, item, base, req):
        calls.append(item["doi"])
        raise LookupError("This identifier has no unique article match in PMC.")
    result = pipeline.collect_run(tmp_path, yes=True, collector=collector)
    assert len(calls) == 2
    assert all(x["reason"] == "This identifier has no unique article match in PMC."
               for x in result["papers"])
    assert result["gallery_stats"]["downloaded"] == 0
    data = read_json(tmp_path / "gallery" / "gallery_data.json")
    assert all(article["abstract"] == "Sleep deprivation experiment." for article in data["articles"])
    assert all(article["bilingual"]["abstract"]["original_text"] == article["abstract"]
               for article in data["articles"])