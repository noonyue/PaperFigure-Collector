"""Exercise the actual file:// gallery with networking disabled (Playwright)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re

from delivery_gate import inspect_gallery, snapshot


def verify_browser(folder, *, executable=None, screenshot=None):
    from playwright.sync_api import sync_playwright

    folder = Path(folder).resolve()
    data = json.loads((folder / "gallery_data.json").read_text(encoding="utf8"))
    static = inspect_gallery(folder)
    checks, errors, remote = {}, [], []
    if not executable:
        edge = (
            Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
            / "Microsoft/Edge/Application/msedge.exe"
        )
        executable = str(edge) if edge.is_file() else None
    with sync_playwright() as driver:
        browser = driver.chromium.launch(
            headless=True,
            **({"executable_path": str(executable)} if executable else {}),
        )
        context = browser.new_context(
            offline=True, viewport={"width": 1440, "height": 1050}
        )
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "request",
            lambda request: (
                remote.append(request.url)
                if re.match(r"https?://", request.url)
                else None
            ),
        )
        page.goto((folder / "index.html").as_uri(), wait_until="load")
        page.wait_for_function(
            "document.querySelector('#collection img') !== null", timeout=15000
        )
        checks["embedded_data_matches"] = (
            json.loads(page.locator("#gallery-data").text_content()) == data
        )
        images = page.locator("#collection img")
        checks["visible_images"] = images.count() > 0
        # Force every lazy preview to decode, including those below the fold.
        checks["all_previews_load"] = page.evaluate("""async () => {
          const images = [...document.querySelectorAll('#collection img')];
          images.forEach(x => x.loading = 'eager');
          const result = await Promise.all(images.map(x => x.decode().then(
            () => x.naturalWidth > 0, () => false)));
          return images.length > 0 && result.every(Boolean);
        }""")
        page.evaluate(
            "window.__pfcImages = [...document.querySelectorAll('#collection img')]"
        )
        checks["default_bilingual"] = (
            page.locator("#language-mode").input_value() == "bilingual"
        )
        checks["language_modes"] = True
        for mode in ("zh-CN", "en", "bilingual"):
            page.locator("#language-mode").select_option(mode)
            checks["language_modes"] &= page.evaluate("""() => {
              const current = [...document.querySelectorAll('#collection img')];
              const mode = document.querySelector('#language-mode').value;
              const blocks = [...document.querySelectorAll('.paper-title .language-block')];
              const visibility = blocks.length > 0 && blocks.every(x =>
                (getComputedStyle(x).display !== 'none') ===
                (mode === 'bilingual' || x.dataset.language === mode));
              return visibility && window.__pfcImages.length === current.length &&
                current.every((item, index) => item === window.__pfcImages[index]);
            }""")
        for language, pattern in (
            ("zh", r"[\u3400-\u9fff]{2,}"),
            ("en", r"[A-Za-z]{5,}"),
        ):
            title = next(
                (
                    a.get("bilingual", {}).get("title", {}).get(language + "_text")
                    or ""
                    for a in data["articles"]
                    if a.get("title") and any(x.get("verified") for f in a["figures"] for x in f["assets"])
                ),
                "",
            )
            match = re.search(pattern, title)
            checks[language + "_search"] = False
            if match:
                page.locator("#search").fill(match.group(0)[:12])
                page.wait_for_timeout(350)
                checks[language + "_search"] = (
                    page.locator("#collection img").count() > 0
                )
        for language, pattern in (
            ("zh", r"[\u3400-\u9fff]{2,}"),
            ("en", r"[A-Za-z]{5,}"),
        ):
            caption = next(
                (
                    f.get("bilingual", {}).get("caption", {}).get(language + "_text")
                    or ""
                    for a in data["articles"]
                    for f in a["figures"]
                    if f["record"].get("caption")
                    and any(x.get("verified") for x in f["assets"])
                ),
                "",
            )
            match = re.search(pattern, caption)
            checks[language + "_caption_search"] = not caption
            if match:
                page.locator("#search").fill(match.group(0)[:12])
                page.wait_for_timeout(350)
                checks[language + "_caption_search"] = (
                    page.locator("#collection img").count() > 0
                )
        page.locator("#search").fill("pfc_no_result_938da17b")
        page.wait_for_timeout(350)
        checks["no_match_search"] = page.locator("#collection img").count() == 0
        page.locator("#reset").click()
        page.wait_for_timeout(350)
        checks["category_filter"] = True
        for category in static["categories"]:
            page.locator("#filter-category").select_option(category)
            page.wait_for_timeout(100)
            checks["category_filter"] &= page.locator("#collection img").count() > 0
        page.locator("#reset").click()
        page.wait_for_timeout(350)
        captioned = next(
            (
                x["preview"]
                for a in data["articles"]
                for f in a["figures"]
                if f["record"].get("caption")
                and f.get("bilingual", {}).get("caption", {}).get("zh_text")
                for x in f["assets"]
                if x.get("verified") and x.get("preview")
            ),
            None,
        )
        first = page.locator("#collection img").first
        if captioned:
            first = next(
                image
                for image in page.locator("#collection img").all()
                if image.get_attribute("src") == captioned
            )
        expected_src = first.get_attribute("src")
        first.click()
        page.locator("#detail").wait_for(state="visible")
        checks["enlarged_image"] = page.locator("#detail-media img").evaluate(
            "async (x) => { await x.decode(); return x.naturalWidth > 0; }"
        )
        slider = page.locator("#detail input[type=range]")
        checks["zoom_control"] = slider.count() == 1
        if slider.count():
            slider.evaluate(
                "(x) => { x.value = '150'; x.dispatchEvent(new Event('input', {bubbles:true})); }"
            )
            checks["zoom_control"] &= (
                slider.input_value() == "150"
                and page.locator("#detail-media img").evaluate("(x) => x.style.width")
                == "150%"
            )
        captions = [
            (
                f["record"].get("caption") or "",
                f.get("bilingual", {}).get("caption", {}).get("zh_text") or "",
            )
            for a in data["articles"]
            for f in a["figures"]
            if any(
                x.get("preview") == expected_src and x.get("verified")
                for x in f["assets"]
            )
        ]
        # text_content includes the full collapsed source caption.
        all_detail = page.locator("#detail-meta").text_content()
        checks["full_source_caption"] = captioned is None or any(
            source and source in all_detail for source, _ in captions
        )
        checks["full_chinese_caption"] = captioned is None or any(
            zh and zh in all_detail for _, zh in captions
        )
        page.locator("#close").click()
        if screenshot:
            page.screenshot(path=str(screenshot), full_page=False)
        checks["offline_no_remote_requests"] = not remote
        checks["no_page_errors"] = not errors
        result = {
            "passed": bool(checks) and all(checks.values()),
            "checks": checks,
            "page_errors": errors,
            "remote_requests": remote,
            "snapshot": snapshot(folder),
            "media_hashes": static["media_hashes"],
        }
        context.close()
        browser.close()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gallery", required=True, type=Path)
    parser.add_argument("--executable", type=Path)
    parser.add_argument("--screenshot", type=Path)
    args = parser.parse_args()
    result = verify_browser(
        args.gallery, executable=args.executable, screenshot=args.screenshot
    )
    (args.gallery / "offline_browser_report.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print(
        json.dumps(
            {k: v for k, v in result.items() if k not in {"media_hashes", "snapshot"}},
            ensure_ascii=False,
        )
    )
    raise SystemExit(0 if result["passed"] else 2)


if __name__ == "__main__":
    main()
