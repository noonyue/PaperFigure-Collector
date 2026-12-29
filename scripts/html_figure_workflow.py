"""Existing legal sources plus structured HTML, independent of article PDF availability."""

from __future__ import annotations

import argparse
from pathlib import Path
import json

from html_figure_acquisition import collect_html
from html_springer import normalize_input
from html_transport import is_pdf_url
from records import write_json


def collect_existing(identifier, output: Path):
    """Use the unchanged PMC/API collector with a PDF-request guard at the session boundary."""
    import research_pipeline as pipeline
    from research_request import make_request

    doi, _ = normalize_input(identifier)
    request = make_request(
        {
            "research_topic": "HTML figure acquisition validation",
            "include_terms": ["figure"],
            "max_papers": 1,
            "include_supplementary": False,
            "figure_categories": ["graphical_abstract", "main", "extended_data"],
        }
    )
    requests = []
    output.mkdir(parents=True, exist_ok=True)
    try:
        with pipeline.core.session() as session:
            send = session.send

            def no_pdf(prepared, **kwargs):
                if is_pdf_url(prepared.url):
                    requests.append(
                        {"url": prepared.url, "status": "pdf_request_prevented"}
                    )
                    raise PermissionError(
                        "PDF requests are disabled in the HTML workflow"
                    )
                requests.append({"url": prepared.url, "status": "requested"})
                return send(prepared, **kwargs)

            session.send = no_pdf
            folder, counts = pipeline.collect_open_archive(
                session, {"doi": doi}, output, request
            )
        return folder / "manifest.json", counts
    finally:
        write_json(output / "request_log.json", {"requests": requests})


def acquire(
    identifier,
    output: Path,
    *,
    source_order=("existing", "html"),
    existing_collector=None,
    html_collector=None,
    article_snapshot=None,
    snapshot_receipt=None,
):
    """Keep source revisions separate; a failed existing/PDF source never prevents HTML."""
    if (
        not source_order
        or len(set(source_order)) != len(source_order)
        or set(source_order) - {"existing", "html"}
    ):
        raise ValueError("Use html and/or existing once each")
    normalize_input(identifier)
    if bool(article_snapshot) != bool(snapshot_receipt):
        raise ValueError("Snapshot and source receipt must be supplied together")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    result_path = output / "sources.json"
    if result_path.exists():
        raise ValueError("Choose a new acquisition output directory")

    def html_source(value, folder):
        return collect_html(
            value,
            folder,
            article_snapshot=article_snapshot,
            snapshot_receipt=snapshot_receipt,
        )

    providers = {
        "existing": existing_collector or collect_existing,
        "html": html_collector or html_source,
    }
    sources, attempts = [], []
    for name in source_order:
        try:
            path, counts = providers[name](identifier, output / name)
            sources.append(
                {
                    "path": str(path.resolve()),
                    "media_root": str(path.parent.resolve()),
                    "source": name,
                }
            )
            attempts.append({"source": name, "status": "completed", "counts": counts})
        except Exception as error:
            attempts.append(
                {"source": name, "status": "failed", "reason": type(error).__name__}
            )
    write_json(
        result_path,
        {
            "input": identifier,
            "source_order": list(source_order),
            "sources": sources,
            "attempts": attempts,
            "pdf_dependency": False,
        },
    )
    return sources, attempts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--id", required=True, help="DOI or official Nature/Springer article URL"
    )
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--source-order",
        default="existing,html",
        help="existing,html or html or html,existing",
    )
    parser.add_argument(
        "--article-html", type=Path, help="Previously saved public HTML, with receipt"
    )
    parser.add_argument(
        "--snapshot-receipt",
        type=Path,
        help="HTTP200 source URL, SHA256 and observed time",
    )
    parser.add_argument(
        "--gallery", type=Path, help="Optional new offline gallery directory"
    )
    parser.add_argument("--translation-config", type=Path)
    args = parser.parse_args()
    sources, attempts = acquire(
        args.id,
        args.output,
        source_order=tuple(args.source_order.split(",")),
        article_snapshot=args.article_html,
        snapshot_receipt=args.snapshot_receipt,
    )
    gallery_status = None
    if args.gallery:
        from gallery_generator import generate
        from delivery_gate import pending_batch

        data = generate(
            [(Path(x["path"]), Path(x["media_root"])) for x in sources],
            args.gallery,
            "HTML网页图件采集 / HTML figure acquisition",
            translation_config=args.translation_config,
        )
        batch = pending_batch(data)
        write_json(args.gallery / "pending_translations.json", batch)
        gallery_status = (
            "in_progress_translation"
            if batch["translations"]
            else "offline_validation_required"
        )
    print(
        json.dumps(
            {
                "sources": sources,
                "attempts": attempts,
                "gallery_status": gallery_status,
            },
            ensure_ascii=False,
        )
    )
    if gallery_status == "in_progress_translation":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
