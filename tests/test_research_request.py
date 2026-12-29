from datetime import date
import json
from pathlib import Path

import pytest

from research_request import from_prompt, load_request, make_request

TODAY=date(2026,11,17)


def test_chinese_prompt_year_scope_terms_and_limit():
    req=from_prompt("检索近五年线粒体动态、神经细胞应激相关的研究论文，优先 Nature、Cell、Science 系列，最多 50 篇。",today=TODAY)
    assert req.date_range == {"start":"2021-11-17","end":"2026-11-17"}
    assert req.include_terms == ["mitochondrial dynamics","neuronal stress"]
    assert "mitochondrial fusion" in req.synonyms["mitochondrial dynamics"]
    assert set(req.journals)=={"series:Nature","series:Cell","series:Science"}
    assert req.max_papers==50
    assert req.article_types==["research_article"]


def test_english_terms_do_not_turn_cell_topic_into_journal():
    req=from_prompt("Search for papers on neuronal cell stress and sleep deprivation",today=TODAY)
    assert req.journals==[]
    assert "sleep deprivation" in req.include_terms
    assert "most recent five years" in req.assumptions[1]
    targeted=from_prompt("Find papers on heart failure; journals: Nature Communications, Nature Cell Biology",today=TODAY)
    assert set(targeted.journals)=={"Nature Cell Biology","Nature Communications"}


def test_yaml_defaults_and_overrides(tmp_path):
    path=tmp_path/"request.yaml"
    path.write_text("research_topic: Sleep deprivation\njournals: [Nature]\ninclude_supplementary: true\n",encoding="utf8")
    req=load_request(path,today=TODAY)
    assert req.max_papers==30
    assert req.figure_categories[-1]=="supplementary"
    assert req.journal_match_mode=="strict"
    assert req.include_retracted is False
    assert req.date_range["end"]==TODAY.isoformat()


@pytest.mark.parametrize("overrides", [{"date_range":{"start":"2026-01-01","end":"2025-01-01"}},
                                      {"api_key":"keep-out"},{"max_papers":False},{"journals":["series:Unknown"]}])
def test_malformed_requests_are_checked(overrides):
    with pytest.raises(ValueError):
        make_request({"research_topic":"Sleep",**overrides},today=TODAY)
