#!/usr/bin/env python3
"""Build a private gallery that opens directly from a local file URL."""
from __future__ import annotations

import argparse
import html
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from gallery_data import INPUT_ERRORS, discover
from gallery_index import build_index
from gallery_report import write_report
from records import read_json, write_json
from bilingual_gallery import enrich_gallery
from translation_engine import TranslationEngine

ASSETS = Path(__file__).resolve().parents[1] / "assets"


def embed_json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=True, allow_nan=False).translate(
        str.maketrans({"<": r"\u003c", ">": r"\u003e", "&": r"\u0026"}))


def render(data: dict) -> str:
    title = html.escape(data["title"], quote=True)
    from delivery_gate import translation_problems
    from gallery_translate import bilingual_records
    pending_count = len({(item["source_sha256"], prefix)
                         for item in bilingual_records(data)
                         for prefix in ("zh", "en")
                         if item["original_text"].strip() and item[prefix + "_status"] in {"pending", "failed"}})
    incomplete = bool(translation_problems(data))
    state = ("预览：译文尚未完成 / Preview: translation incomplete" if incomplete else
             "本地图片与双语内容 / Local figures and bilingual text")
    progress = (f"{state} · 待译条目 / Pending: {pending_count}" if incomplete else
                "中文与英文文本已完成 / Chinese and English text complete")
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src file: 'self'; style-src file: 'self'; img-src file: 'self'; base-uri 'none'; form-action 'none'; connect-src 'none'; object-src 'none'">
<title>{title} · PaperFigure Collector</title>
<link rel="stylesheet" href="assets/gallery.css">
<link rel="stylesheet" href="assets/bilingual.css">
<script src="assets/bilingual.js" defer></script>
<script src="assets/gallery.js" defer></script>
</head><body>
<header class="mast">
<div class="wrap mast-inner"><strong>PaperFigure Collector</strong><span>私有离线图库</span></div>
</header>
<main class="wrap">
<div class="language-picker"><label for="language-mode" data-ui="语言">语言</label><select id="language-mode" aria-label="Language"><option value="zh-CN">简体中文</option><option value="en">English</option><option value="bilingual" selected>中英双语 / Chinese + English</option></select></div>
<section class="intro"><div><h1>{title}</h1><p id="build-time"></p></div><div id="metrics" class="metrics"></div></section>
<section class="controls" aria-label="筛选图库">
<label class="search" for="search">搜索论文或图件<input id="search" type="search" placeholder="标题、DOI、作者、图号或图注"></label>
<div id="facets" class="facets"></div>
<div class="toolbar"><strong id="results" aria-live="polite"></strong><div class="actions">
<button id="reset" type="button">清空筛选</button><button id="select-filtered" type="button">选择筛选结果</button>
<button id="clear-selection" type="button">清除已选</button><button id="export" class="primary" type="button">导出选择清单 (0)</button>
</div></div></section>
<p class="delivery-status" role="status">{html.escape(progress)}</p>
<div id="input-errors"></div>
<div id="collection"></div>
</main>
<dialog id="detail"><header class="dialog-head"><h2 id="detail-title"></h2><button id="close" type="button">关闭</button></header>
<div id="detail-media"></div><div id="detail-meta"></div></dialog>
<script id="gallery-data" type="application/json">{embed_json(data)}</script>
</body></html>
"""


def generate(sources: list[tuple[Path, Path | None]], output: Path, title: str,
             audits: list[Path] = (), *, translation_config: Path | None = None, translator=None) -> dict:
    output = output.resolve()
    if output.exists():
        raise ValueError("Choose a new gallery output directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".gallery-build-", dir=output.parent) as run:
        staging = Path(run) / "gallery"
        staging.mkdir()
        reports, bad_audits = [], []
        for path in audits:
            try:
                report = read_json(path)
                if not report.get("revision_id") or not report.get("doi"):
                    raise ValueError("Independent audit requires a DOI and a revision ID")
                reports.append(report)
            except INPUT_ERRORS as error:
                bad_audits.append({"input": path.name, "error": str(error)})
        data = build_index(sources, staging, title, reports)
        data["errors"].extend(bad_audits)
        enrich_gallery(data, translator or TranslationEngine.configured(translation_config))
        data["stats"]["input_errors"] = len(data["errors"])
        for name in ("gallery.css", "gallery.js", "bilingual.css", "bilingual.js"):
            shutil.copyfile(ASSETS / name, staging / "assets" / name)
        write_json(staging / "gallery_data.json", data)
        write_json(staging / "selection.json", {"schema_version": "1.0", "export_selection_time": None, "items": []})
        (staging / "index.html").write_text(render(data), encoding="utf-8")
        write_report(staging / "gallery_report.md", data)
        if output.exists():
            raise ValueError("Gallery output appeared during build")
        staging.rename(output)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, action="append", default=[], help="Archive file or directory")
    parser.add_argument("--source", nargs=2, action="append", default=[], type=Path, metavar=("INVENTORY", "MEDIA_ROOT"))
    parser.add_argument("--audit", type=Path, action="append", default=[], help="Independent Phase 2A audit result")
    parser.add_argument("--translation-config", type=Path, help="Optional translation provider YAML; otherwise translations stay pending")
    parser.add_argument("--title", default="论文图件库")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    overrides = {pair[0].resolve(): pair[1] for pair in args.source}
    sources = [(path, None) for path in discover(args.input) if path not in overrides]
    sources.extend(overrides.items())
    try:
        data = generate(sources, args.output, args.title, args.audit, translation_config=args.translation_config)
    except INPUT_ERRORS as error:
        parser.exit(2, f"{error}\n")
    print(f"{args.output.resolve() / 'index.html'} ({data['stats']['versions']} article revisions)")


if __name__ == "__main__":
    main()
