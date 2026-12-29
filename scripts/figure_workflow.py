"""Primary search-to-figures workflow; report-only search remains a separate step."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from delivery_gate import inspect_gallery, pending_batch
from gallery_translate import complete_gallery
from translation_engine import TranslationEngine
from research_pipeline import collect_run, load_request, new_run, screen_run, search_run


def _complete_and_check(
    gallery, *, translation_config=None, browser_check=None, include_supplementary=False
):
    gallery = Path(gallery).resolve()
    if translation_config:
        complete_gallery(gallery, TranslationEngine.configured(translation_config))
    data = json.loads((gallery / "gallery_data.json").read_text(encoding="utf8"))
    batch = pending_batch(data)
    pending_path = gallery / "pending_translations.json"
    pending_path.write_text(
        json.dumps(batch, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    report_path = gallery / "offline_browser_report.json"
    if browser_check is None:
        from delivery_browser import verify_browser

        browser_check = verify_browser
    try:
        browser = browser_check(gallery)
        report_path.write_text(
            json.dumps(browser, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    except Exception as error:
        # Previews remain usable. A failed check must not reuse an old passing report.
        report_path.write_text(
            json.dumps({"passed": False, "reason": type(error).__name__}),
            encoding="utf8",
        )
    result = inspect_gallery(
        gallery, browser_report=report_path, include_supplementary=include_supplementary
    )
    (gallery / "delivery_report.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    return result


def finalize_gallery(gallery, **options):
    """Invalidate prior success before any translation or validation can fail."""
    gallery = Path(gallery).resolve()
    report_path = gallery / "delivery_report.json"
    pending = {
        "ready": False,
        "status": "in_progress",
        "verified_viewable_assets": None,
        "problems": ["validation_in_progress"],
    }
    (gallery / "offline_browser_report.json").write_text(
        json.dumps({"passed": False, "reason": "validation_in_progress"}),
        encoding="utf8",
    )
    report_path.write_text(json.dumps(pending), encoding="utf8")
    try:
        return _complete_and_check(gallery, **options)
    except Exception as error:
        pending["problems"] = [
            "completion_or_validation_failed:" + type(error).__name__
        ]
        report_path.write_text(
            json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
        return pending


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_subparsers(dest="action", required=True)
    run = action.add_parser("run", help="Search, screen, acquire, translate, validate")
    source = run.add_mutually_exclusive_group(required=True)
    source.add_argument("--request", type=Path)
    source.add_argument(
        "--run-dir",
        type=Path,
        help="Resume already screened papers without replacing decisions",
    )
    run.add_argument("--output", type=Path, default=Path("runs"))
    run.add_argument(
        "--yes",
        action="store_true",
        help="Authorize public figure acquisition for this request",
    )
    finish = action.add_parser("finalize", help="Translate/check an existing gallery")
    finish.add_argument("--gallery", required=True, type=Path)
    for step in (run, finish):
        step.add_argument("--translation-config", type=Path)
        step.add_argument("--include-supplementary", action="store_true")
        step.add_argument(
            "--package",
            type=Path,
            help="Write a verified gallery ZIP after the delivery gate passes",
        )
    args = parser.parse_args()
    if args.action == "run":
        if not args.yes:
            parser.error(
                "Use --yes for the requested figure acquisition; no metadata-only final delivery is produced."
            )
        if args.request:
            request = load_request(args.request)
            if request.include_supplementary and not args.include_supplementary:
                parser.error(
                    "Supplementary acquisition requires --include-supplementary."
                )
            folder = new_run(args.output.resolve())
            search_run(request, folder)
            screen_run(folder)
        else:
            folder = args.run_dir.resolve(strict=True)
            from research_pipeline import loaded_request

            if (
                loaded_request(folder).include_supplementary
                and not args.include_supplementary
            ):
                parser.error(
                    "Supplementary acquisition requires --include-supplementary."
                )
        prior = os.environ.get("PFC_TRANSLATION_CONFIG")
        try:
            if args.translation_config:
                os.environ["PFC_TRANSLATION_CONFIG"] = str(
                    args.translation_config.resolve()
                )
            outcome = collect_run(folder, yes=True)
        finally:
            if prior is None:
                os.environ.pop("PFC_TRANSLATION_CONFIG", None)
            else:
                os.environ["PFC_TRANSLATION_CONFIG"] = prior
        gallery = (folder / outcome["gallery"]).parent
    else:
        gallery = args.gallery.resolve(strict=True)
    result = finalize_gallery(
        gallery,
        translation_config=args.translation_config,
        include_supplementary=args.include_supplementary,
    )
    print(
        json.dumps(
            {
                "status": result["status"],
                "gallery": str(gallery / "index.html"),
                "viewable_assets": result["verified_viewable_assets"],
                "problems": result["problems"],
            },
            ensure_ascii=False,
        )
    )
    if result["ready"] and args.package:
        from gallery_package import package_gallery

        print(
            json.dumps(
                package_gallery(
                    gallery,
                    args.package,
                    include_supplementary=args.include_supplementary,
                ),
                ensure_ascii=False,
            )
        )
    raise SystemExit(0 if result["ready"] else 2)


if __name__ == "__main__":
    main()
