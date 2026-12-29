"""Bilingual search and screening report, without changing screening decisions."""

from collections import Counter
from html import escape
from bilingual_reports import companions, document, reason_text, ui
from gallery_data import doi_link
from records import write_json
from translation_engine import TranslationEngine


def h(value):
    return escape(str(value if value is not None else "unknown"), quote=True)


def render_report(folder, plan, log, decisions):
    rows = companions(decisions)
    records = []

    def bi(record):
        index = len(records)
        records.append(record)
        return (
            '<div data-bi="' + str(index) + '">' + h(record["original_text"]) + "</div>"
        )

    request = plan["request"]
    parts = [
        "<h1>" + ui("文献检索与筛选", "Literature search and screening") + "</h1>",
        bi(
            TranslationEngine.configured()
            .translate(request["research_topic"])
            .to_dict()
        ),
        "<p>"
        + ui("检索时间", "Search date")
        + " "
        + h(plan["created_at"])
        + " · "
        + ui("日期范围", "Date range")
        + " "
        + h(request["date_range"]["start"])
        + " — "
        + h(request["date_range"]["end"])
        + "</p>",
        "<section><p>"
        + ui("原始记录", "Raw records")
        + " "
        + h(log["raw_count"])
        + " · "
        + ui("去重后", "After deduplication")
        + " "
        + str(len(decisions))
        + "</p><h2>"
        + ui("数据库来源", "Database sources")
        + "</h2><ul>",
    ]
    for name, info in log["providers"].items():
        parts.append(
            "<li>"
            + h(name)
            + " · "
            + ui("入库", "Collected")
            + " "
            + h(info["records"])
            + " · "
            + ui("数据库命中", "Database hits")
            + " "
            + h(info["query_hits"])
        )
        if info.get("error"):
            parts.append(" · " + ui("错误", "Error") + " " + h(info["error"]))
        parts.append("</li>")
    parts.append("</ul><h2>" + ui("实际检索词", "Executed queries") + "</h2><ul>")
    for item in log["requests"]:
        for key, value in item["params"].items():
            if key in {
                "search",
                "search.semantic",
                "query",
                "term",
                "query.bibliographic",
            }:
                parts.append(
                    "<li>"
                    + h(item["provider"])
                    + " · "
                    + h(key)
                    + " · "
                    + h(value)
                    + "</li>"
                )
    parts.append(
        "</ul><p>"
        + ui("期刊范围", "Journal scope")
        + " "
        + h(", ".join(request["journals"]) or "All")
        + "</p></section>"
    )
    # Preserve the Phase 2D distributions and duplicate statistics.
    distribution = lambda values: h(
        " · ".join(f"{k} {n}" for k, n in Counter(values).most_common())
    )
    parts.append(
        "<section><p>"
        + ui("DOI 记录", "DOI records")
        + " "
        + h(log.get("doi_before"))
        + " → "
        + h(log.get("doi_after"))
        + " · "
        + ui("精确合并数", "Exact merges")
        + " "
        + h(log.get("duplicate_count"))
        + "</p>"
    )
    for zh, en, values in [
        (
            "期刊分布",
            "Journal distribution",
            [r.get("canonical_journal") or "unknown" for r in decisions],
        ),
        (
            "年份分布",
            "Year distribution",
            [(r.get("publication_date") or "unknown")[:4] for r in decisions],
        ),
        (
            "文章类型分布",
            "Article type distribution",
            [r.get("article_type") for r in decisions],
        ),
    ]:
        parts.append("<p>" + ui(zh, en) + " " + distribution(values) + "</p>")
    parts.append(
        "<p>"
        + ui("期刊匹配模式", "Journal matching mode")
        + " "
        + h(request.get("journal_match_mode"))
        + "</p></section>"
    )
    labels = {
        "included": ("纳入", "Included"),
        "needs_review": ("待核查", "Needs review"),
        "excluded": ("排除", "Excluded"),
    }
    counts = Counter(x["screening_status"] for x in decisions)
    for status in labels:
        parts.append(
            "<h2>" + ui(*labels[status]) + " · " + str(counts[status]) + "</h2><ol>"
        )
        for row, translation in zip(decisions, rows):
            if row["screening_status"] != status:
                continue
            link = doi_link(row.get("doi"))
            parts.append("<li>" + bi(translation["title"]))
            if link:
                parts.append(
                    '<a rel="noreferrer" href="'
                    + h(link)
                    + '">'
                    + h(row["doi"])
                    + "</a>"
                )
            # Formal journal names, author names and identifiers remain unchanged.
            parts.append(
                "<p>"
                + h(row.get("canonical_journal"))
                + " · "
                + h(row.get("publication_date"))
                + " · "
                + h(row.get("article_type"))
                + "</p>"
            )
            if row.get("abstract"):
                parts.append(
                    "<details><summary>"
                    + ui("摘要", "Abstract")
                    + "</summary>"
                    + bi(translation["abstract"])
                    + "</details>"
                )
            reasons = row.get("exclusion_reason") or []
            parts.append(
                "<p>"
                + (
                    ", ".join(reason_text(c) for c in reasons)
                    if reasons
                    else ui("满足条件", "Meets criteria")
                )
                + "</p></li>"
            )
        parts.append("</ol>")
    output = document(
        folder,
        "文献检索与筛选 / Literature search and screening",
        "".join(parts),
        records,
    )
    (folder / "search_report.html").write_text(output, encoding="utf8")
    # Same decisions, separate bilingual presentation entry point.
    (folder / "screening_report.html").write_text(output, encoding="utf8")
    write_json(
        folder / "search_report.bilingual.json",
        {"schema_version": "1.0", "papers": rows},
    )
