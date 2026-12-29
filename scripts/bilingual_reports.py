"""Safe bilingual report presentation and companion records, separate from decisions."""

from html import escape
from pathlib import Path
import json
import shutil
from translation_engine import TranslationEngine

REASONS = {
    "missing_bibliographic_identity": (
        "缺少文献身份信息",
        "Missing bibliographic identity",
    ),
    "non_research_publication_notice_or_preprint": (
        "非研究论文、出版通知或预印本",
        "Non-research notice or preprint",
    ),
    "article_type_not_confirmed": (
        "原创研究类型未确认",
        "Original research type not confirmed",
    ),
    "sources_disagree_on_article_type": (
        "数据库对文章类型的记录不一致",
        "Sources disagree on article type",
    ),
    "retracted_or_concern_flag": ("存在撤稿或关注标记", "Retraction or concern flag"),
    "author_manuscript_not_requested": (
        "未请求作者稿",
        "Author manuscript not requested",
    ),
    "reviewed_preprint_not_in_formal_scope": (
        "已评审预印本不在正式出版范围",
        "Reviewed preprint outside formal scope",
    ),
    "conflicting_database_identifiers": (
        "数据库身份标识冲突",
        "Conflicting database identifiers",
    ),
    "similar_title_year_author": (
        "相似题名、年份和作者需核对",
        "Similar title, year and author need review",
    ),
    "conflicting_journal_identity": ("期刊身份冲突", "Conflicting journal identity"),
    "journal_out_of_scope": ("不在期刊范围内", "Journal outside selected scope"),
    "journal_unknown": ("期刊未知", "Journal unknown"),
    "publisher_unknown": ("出版社未知", "Publisher unknown"),
    "publisher_out_of_scope": ("不在出版社范围内", "Publisher outside selected scope"),
    "publication_date_unknown": ("出版日期未知", "Publication date unknown"),
    "date_precision_insufficient_at_boundary": (
        "日期精度不足以确认边界",
        "Date precision insufficient at boundary",
    ),
    "open_access_not_confirmed": ("开放获取状态未确认", "Open access not confirmed"),
    "full_text_not_confirmed": (
        "全文可用性未确认",
        "Full text availability not confirmed",
    ),
    "excluded_topic_term": ("命中排除主题词", "Excluded topic term matched"),
    "below_relevance_threshold": ("低于相关性阈值", "Below relevance threshold"),
    "max_papers_limit": ("达到论文数量上限", "Maximum paper count reached"),
    "outside_date_range": ("超出日期范围", "Outside date range"),
    "date_unknown": ("出版日期未知", "Publication date unknown"),
    "not_original_research": ("非原创研究", "Not original research"),
    "retracted": ("已撤稿", "Retracted"),
    "journal_not_allowed": ("不在选定期刊范围", "Outside selected journals"),
    "low_relevance": ("主题相关性不足", "Insufficient topic relevance"),
    "paper_limit": ("达到篇数上限", "Paper limit reached"),
    "type_unknown": ("文章类型待确认", "Article type needs confirmation"),
    "crossref_metadata_conflict": (
        "Crossref 元数据存在冲突",
        "Conflicting Crossref metadata",
    ),
    "not_prioritized_after_topic_review_with_50_paper_cap": (
        "主题核对后未优先纳入，篇数上限50",
        "Not prioritized after topic review; 50-paper cap",
    ),
}


def ui(zh, en):
    return (
        '<span data-ui="'
        + escape(zh, quote=True)
        + '" data-en="'
        + escape(en, quote=True)
        + '">'
        + escape(zh)
        + " / "
        + escape(en)
        + "</span>"
    )


def reason_text(code):
    return ui(*REASONS[code]) if code in REASONS else escape(code)


def document(folder, title, body, records):
    folder = Path(folder)
    assets = folder / "presentation-assets"
    assets.mkdir(exist_ok=True)
    source = Path(__file__).resolve().parents[1] / "assets"
    for name in ("bilingual.css", "bilingual.js", "report.js"):
        shutil.copyfile(source / name, assets / name)
    encoded = (
        json.dumps(records, ensure_ascii=True)
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )
    return (
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src file: 'self'; style-src file: 'self'; base-uri 'none'; connect-src 'none'">
<title>"""
        + escape(title)
        + """</title><link rel="stylesheet" href="presentation-assets/bilingual.css">
<script src="presentation-assets/bilingual.js" defer></script><script src="presentation-assets/report.js" defer></script>
<body class="report"><div class="language-picker">"""
        + ui("语言", "Language")
        + """<select id="language-mode" aria-label="Language">
<option value="zh-CN">简体中文</option><option value="en">English</option><option value="bilingual" selected>中英双语 / Chinese + English</option></select></div>"""
        + body
        + """
<script id="report-data" type="application/json">"""
        + encoded
        + "</script></body></html>"
    )


def companions(rows, engine=None):
    engine = engine or TranslationEngine.configured()
    result = []
    for row in rows:
        prior = row.get("bilingual") or {}
        result.append(
            {
                "paper_id": row.get("paper_id"),
                "doi": row.get("doi"),
                "title": engine.translate(
                    row.get("title"), existing=prior.get("title")
                ).to_dict(),
                "abstract": engine.translate(
                    row.get("abstract"), existing=prior.get("abstract")
                ).to_dict(),
                "screening_status": row.get("screening_status"),
                "exclusion_reasons": [
                    {
                        "code": c,
                        "bilingual": engine.translate(c.replace("_", " ")).to_dict(),
                    }
                    for c in row.get("exclusion_reason", [])
                ],
            }
        )
    return result
