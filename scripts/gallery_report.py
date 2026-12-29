"""Write a human-readable build report from the verified gallery index."""
from __future__ import annotations

from pathlib import Path


def cell(value) -> str:
    text = "unknown" if value is None else str(value)
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    for char in ("\\", "|", "\x60", "[", "]", "*", "_"):
        text = text.replace(char, "\\" + char)
    return " ".join(text.split())


def write_report(path: Path, data: dict) -> None:
    stats = data["stats"]
    lines = [
        "# 离线图库运行报告 / Offline gallery report", "", f"图库 / Gallery：{cell(data['title'])}", f"生成时间 / Generated：{data['generated_at']}", "",
        "| 指标 / Metric | 数量 / Count |", "| --- | ---: |",
    ]
    for key, label in {
        "inputs": "输入文件", "papers": "有效论文", "versions": "论文版本",
        "figures": "父级或独立图件", "figure_records": "图件记录（含面板）",
        "assets": "素材引用", "unique_files": "已核实的独立文件", "downloaded": "已核实的素材引用",
        "unpreviewable": "无预览素材", "unknown_rights": "权限未知素材",
        "unverified_versions": "版本待核查", "missing_files": "缺失或哈希未验证素材",
        "unmatched_figures": "独立核查未匹配项", "input_errors": "输入异常",
    }.items():
        english={"inputs":"Input files","papers":"Papers","versions":"Versions","figures":"Parent or standalone figures","figure_records":"Figure records including panels","assets":"Asset references","unique_files":"Verified unique files","downloaded":"Verified asset references","unpreviewable":"No preview","unknown_rights":"Rights unknown","unverified_versions":"Version needs review","missing_files":"Missing or unverified hash","unmatched_figures":"Unmatched independent audit","input_errors":"Input errors"}
        lines.append(f"| {label} / {english[key]} | {stats[key]} |")
    for category, count in stats["categories"].items():
        lines.append(f"| {cell(category)} | {count} |")
    lines += ["", "## 异常与待复核 / Errors and review items", "",
              "| DOI 或输入 / Input | 图号 / Figure | 原因 / Reason |", "| --- | --- | --- |"]
    for error in data["errors"]:
        lines.append(f"| {cell(error['input'])} | unknown | {cell(error['error'])} |")
    for article in data["articles"]:
        doi = cell(article["revision"]["doi"])
        if article["ga_status"] == "candidate_needs_review":
            lines.append(f"| {doi} | Graphical Abstract | {cell(article['ga_reason'] or 'candidate_needs_review')} |")
        if not article["revision"]["version_verified"]:
            lines.append(f"| {doi} | — | 版次证据未确认 / Revision evidence unconfirmed |")
        for figure in article["figures"]:
            label = cell(figure["record"]["source_label"])
            if not figure["assets"] and figure["status"] != "downloaded":
                lines.append(f"| {doi} | {label} | {cell(figure['status'])} |")
            for asset in figure["assets"]:
                if asset["reason"]:
                    lines.append(f"| {doi} | {label} | {cell(asset['reason'])} |")
        for row in article["findings"]:
            if row["status"] not in {"matched", "not_checked", "confirmed_not_provided"}:
                lines.append(f"| {doi} | {cell(row['label'])} | {cell(row['original_status'])} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
