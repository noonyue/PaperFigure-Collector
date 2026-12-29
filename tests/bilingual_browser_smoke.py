"""Real file:// offline browser acceptance. Run separately from pytest."""

from pathlib import Path
from hashlib import sha256
import argparse
import json
from playwright.sync_api import sync_playwright, expect

parser = argparse.ArgumentParser()
parser.add_argument("gallery", type=Path)
parser.add_argument("--artifacts", type=Path, required=True)
args = parser.parse_args()
root = args.gallery.resolve()
out = args.artifacts.resolve()
out.mkdir(parents=True, exist_ok=True)
data = json.loads((root / "gallery_data.json").read_text(encoding="utf8"))
results = {
    "gallery": str(root),
    "offline": True,
    "checks": {},
    "page_errors": [],
    "remote_requests": [],
}
for a in data["articles"]:
    for f in a["figures"]:
        for asset in f["assets"]:
            if asset["verified"]:
                assert (
                    sha256((root / asset["original"]).read_bytes()).hexdigest()
                    == asset["record"]["sha256"]
                )
results["checks"]["hash_verified"] = data["stats"]["downloaded"]
with sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        headless=True,
        args=["--disable-background-networking"],
    )
    context = browser.new_context(
        offline=True, viewport={"width": 1440, "height": 1050}
    )
    page = context.new_page()
    all_requests = []
    page.on("pageerror", lambda error: results["page_errors"].append(str(error)))
    page.on("request", lambda request: all_requests.append(request.url))
    page.goto((root / "index.html").as_uri(), wait_until="load")
    expect(page.locator(".paper")).to_have_count(50)
    expect(page.locator(".figure-card")).to_have_count(311)
    assert page.locator("html").get_attribute("data-language") == "bilingual"
    assert page.locator("#language-mode").input_value() == "bilingual"
    results["checks"]["default_bilingual"] = True
    page.locator("#search").fill("褪黑素")
    page.wait_for_timeout(250)
    assert page.locator(".paper").count() == 1
    results["checks"]["chinese_title_search"] = page.locator(".figure-card").count()
    page.locator("#search").fill("melatonin")
    page.wait_for_timeout(250)
    assert page.locator(".paper").count() == 1
    results["checks"]["english_title_search"] = page.locator(".figure-card").count()
    page.locator("#search").fill("倒置相差")
    page.wait_for_timeout(250)
    assert page.locator(".figure-card").count() == 1
    results["checks"]["chinese_caption_search"] = True
    card = page.locator(".figure-card").first
    expect(card.locator('.language-block[data-language="zh-CN"]')).to_be_visible()
    expect(card.locator('.language-block[data-language="en"]')).to_be_visible()
    card.locator(".figure-image").click()
    expect(page.locator("#detail")).to_be_visible()
    # Modes must keep the original image node and should issue zero new image requests.
    image = page.locator("#detail-media img")
    expect(image).to_be_visible()
    image.evaluate("(img)=>{img.dataset.languageNode='preserve';}")
    page.wait_for_function(
        'document.querySelector("#detail-media img").complete && document.querySelector("#detail-media img").naturalWidth>0'
    )
    page.locator("#detail input[type=range]").evaluate(
        "(el)=>{el.value=200;el.dispatchEvent(new Event('input'));}"
    )
    page.locator("#detail-meta .language-block[data-language=en] summary").click()
    assert not page.locator("#detail-meta .language-block[data-language=en]").evaluate(
        "(d)=>d.open"
    )
    before = len(all_requests)
    page.evaluate("PFC.setMode('zh-CN')")
    assert (
        page.locator("#detail-media img").get_attribute("data-language-node")
        == "preserve"
    )
    assert image.evaluate("(i)=>i.style.width") == "200%"
    expect(
        page.locator('#detail-meta .language-block[data-language="en"]')
    ).not_to_be_visible()
    page.evaluate("PFC.setMode('en')")
    expect(
        page.locator('#detail-meta .language-block[data-language="zh-CN"]')
    ).not_to_be_visible()
    assert page.locator("#close").inner_text() == "Close"
    page.evaluate("PFC.setMode('bilingual')")
    assert len(all_requests) == before
    assert not page.locator("#detail-meta .language-block[data-language=en]").evaluate(
        "(d)=>d.open"
    )
    results["checks"]["three_modes_preserve_image_zoom_and_collapse"] = True
    results["checks"]["language_switch_requests"] = 0
    # Open source language again; rendered original must be byte-for-byte text equal.
    page.locator("#detail-meta .language-block[data-language=en] summary").click()
    original = page.locator(
        "#detail-meta .language-block[data-language=en] .translated-text"
    ).inner_text()
    source = next(
        f["record"]["caption"]
        for a in data["articles"]
        for f in a["figures"]
        if "Morphological analysis of cells." in (f["record"].get("caption") or "")
    )
    assert original == source
    results["checks"]["original_caption_exact"] = True
    page.locator("#close").click()
    page.locator("#reset").click()
    page.locator("#filter-category").select_option("extended_data")
    assert page.locator(".figure-card").count() == 67
    page.locator("#reset").click()
    page.locator("#filter-category").select_option("graphical_abstract")
    assert page.locator(".figure-card").count() == 6
    page.locator("#reset").click()
    page.locator("#search").fill("melatonin")
    page.wait_for_timeout(250)
    page.evaluate("window.scrollTo(0,0)")
    page.screenshot(path=str(out / "bilingual-zh-en.png"))
    page.locator("#language-mode").select_option("en")
    page.screenshot(path=str(out / "english.png"))
    page.locator("#language-mode").select_option("zh-CN")
    page.screenshot(path=str(out / "chinese.png"))
    results["checks"]["offline_categories_and_screenshots"] = True
    # The full report uses the same safe local assets, not a network translation endpoint.
    page.goto((root.parent / "search_report.html").as_uri(), wait_until="load")
    expect(page.locator("#language-mode")).to_have_value("bilingual")
    page.locator("#language-mode").select_option("en")
    assert "Literature search and screening" in page.locator("h1").inner_text()
    results["checks"]["bilingual_search_and_screening_report"] = True
    # Source and translated strings must not become executable markup.
    malicious = {
        "original_text": "<img src=x onerror=window.PFC_XSS=1><script>window.PFC_XSS=1</script>",
        "source_language": "en",
        "zh_text": "<img src=x onerror=window.PFC_XSS=1>恶意译文",
        "en_text": "<svg onload=window.PFC_XSS=1>",
        "zh_status": "machine_translated",
        "en_status": "source_original",
    }
    safe = page.evaluate(
        "(record)=>{const box=PFC.content(record,record.original_text);document.body.append(box);return box.querySelectorAll('img,script,svg').length===0&&window.PFC_XSS===undefined;}",
        malicious,
    )
    assert safe
    results["checks"]["xss_text_nodes"] = True
    results["remote_requests"] = [
        u for u in all_requests if u.startswith(("https://", "http://"))
    ]
    assert not results["page_errors"] and not results["remote_requests"], results
    browser.close()
(out / "browser_result.json").write_text(
    json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8"
)
print(json.dumps(results, ensure_ascii=False))
