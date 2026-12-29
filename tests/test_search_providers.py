import json
from types import SimpleNamespace

from research_request import make_request
from search_providers import crossref,europe_pmc,openalex,pubmed
from search_providers.common import Client


def query(**overrides):
    return make_request({"research_topic":"Sleep","candidate_limit":3,**overrides})


class FakeClient:
    def __init__(self,*answers):
        self.answers=iter(answers)
        self.calls=[]
        self.hits={}
        self.retrieved_at="2026-11-17T00:00:00Z"
    def json(self,name,url,params=None):
        self.calls.append((name,url,params))
        return next(self.answers)
    def get(self,name,url,params=None):
        self.calls.append((name,url,params))
        return next(self.answers)


def test_openalex_cursor_keyword_query(monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY","fixture-key")
    work={"id":"https://openalex.org/W77","abstract_inverted_index":{"Results":[0],"show":[1]},"title":"Study","type":"article"}
    client=FakeClient({"meta":{"count":2,"next_cursor":"next"},"results":[work]},
                      {"meta":{"count":2},"results":[{**work,"id":"https://openalex.org/W78"}]})
    rows=list(openalex.search(client,query()))
    assert [x.openalex_id for x in rows]==["W77","W78"]
    assert rows[0].abstract=="Results show"
    assert "search" in client.calls[0][2]
    assert client.calls[1][2]["cursor"]=="next"


def test_europe_pmc_core_pagination_and_identifiers():
    row={"source":"MED","id":"123","pmcid":"PMC55","doi":"10.1234/TEST","title":"Study",
         "pubTypeList":{"pubType":["research article"]},"isOpenAccess":"Y"}
    client=FakeClient({"hitCount":2,"nextCursorMark":"other","resultList":{"result":[row]}},
                      {"hitCount":2,"resultList":{"result":[{**row,"id":"124"}]}})
    items=list(europe_pmc.search(client,query(journals=["Nature"])))
    assert (items[0].pmid,items[0].pmcid,items[0].doi,items[0].oa_status)==("123","PMC55","10.1234/test","open")
    assert "JOURNAL:" in client.calls[0][2]["query"]
    assert client.calls[1][2]["cursorMark"]=="other"


def test_pubmed_esearch_summary_and_fetch_mesh():
    xml=b'''<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>12</PMID>
<Article><ArticleTitle>A <i>result</i></ArticleTitle><Journal><Title>Nature</Title></Journal>
<Abstract><AbstractText Label="RESULTS">Observed effect.</AbstractText></Abstract>
<PublicationTypeList><PublicationType>Clinical Trial</PublicationType></PublicationTypeList></Article>
<MeshHeadingList><MeshHeading><DescriptorName>Sleep</DescriptorName></MeshHeading></MeshHeadingList>
</MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="doi">10.1234/a</ArticleId>
<ArticleId IdType="pmc">PMC123</ArticleId></ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>'''
    client=FakeClient({"esearchresult":{"count":"1","idlist":["12"]}},{"result":{"12":{"issn":"0028-0836"}}},xml)
    row,=pubmed.search(client,query())
    assert (row.pmid,row.pmcid,row.article_type)==("12","PMC123","research_article")
    assert row.mesh==["Sleep"]
    assert [x[1].split("/")[-1] for x in client.calls]==["esearch.fcgi","esummary.fcgi","efetch.fcgi"]


def test_crossref_exact_metadata():
    client=FakeClient({"message":{"DOI":"10.1234/X","title":["Work"],"container-title":["Nature"],"ISSN":["0028-0836"],
                                  "type":"journal-article","published":{"date-parts":[[2025,2,3]]}}})
    row=crossref.lookup(client,"https://doi.org/10.1234/x")
    assert row.doi=="10.1234/x" and row.publication_date=="2025-02-03"
    assert row.article_type=="journal_article"
    assert "%2F" in client.calls[0][1]


def test_throttle_retry_cache_and_no_credential_in_log(tmp_path,monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY","test-secret-key")
    waits=[]
    class Session:
        headers={}
        def __init__(self): self.calls=[]
        def get(self,url,**kw):
            self.calls.append(kw)
            if len(self.calls)==1: return SimpleNamespace(status_code=429,headers={"Retry-After":"1"})
            return SimpleNamespace(status_code=200,headers={},content=b'{"results":[]}')
    net=Session()
    client=Client(tmp_path,session=net,pause=waits.append)
    assert client.json("openalex",openalex.URL,{"search":"sleep"})=={"results":[]}
    assert 1 in waits
    assert net.calls[0]["headers"]["Authorization"]=="Bearer test-secret-key"
    assert client.json("openalex",openalex.URL,{"search":"sleep"})=={"results":[]}
    assert len(net.calls)==2
    assert client.events[-1]["status"]=="cache"
    assert "test-secret-key" not in json.dumps(client.events)


def test_openalex_semantic_supported_filter_and_result_cap():
    work={"id":"https://openalex.org/W77","title":"Study","type":"article"}
    client=FakeClient({"meta":{"count":1},"results":[work]})
    rows=list(openalex.search(client,query(openalex_mode="semantic")))
    assert len(rows)==1
    params=client.calls[0][2]
    assert "search.semantic" in params and "cursor" not in params
    assert set(params)=={"search.semantic","filter","per-page"}
    assert params["filter"].startswith("publication_year:")
