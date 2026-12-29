from pathlib import Path
import argparse, json
from playwright.sync_api import sync_playwright, expect

parser = argparse.ArgumentParser(description="Run the optional Edge file URL demo smoke test")
parser.add_argument("gallery", type=Path)
parser.add_argument("--artifacts", required=True, type=Path)
args = parser.parse_args()
stage = args.artifacts
stage.mkdir(parents=True, exist_ok=True)
root = args.gallery
url=(root/'index.html').resolve().as_uri()
events=[]
requests=[]
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
                              args=['--disable-background-networking','--disable-component-update'])
    context=browser.new_context(offline=True,accept_downloads=True,viewport={'width':1420,'height':950})
    page=context.new_page()
    page.on('pageerror',lambda err: events.append(str(err)))
    page.on('request',lambda req: requests.append(req.url))
    page.goto(url)
    expect(page.locator('.paper')).to_have_count(36)
    expect(page.locator('h1')).to_contain_text('线粒体与神经应激')
    page.screenshot(path=str(stage/'phase2c-gallery-screenshot.png'))
    ga=page.locator('.paper[data-revision="pmc:PMC11525032.1"] .figure-card[data-category="graphical_abstract"]')
    expect(ga).to_have_count(1)
    ga.locator('.figure-image').click()
    expect(page.locator('dialog')).to_be_visible()
    expect(page.locator('#detail-meta')).to_contain_text('权限未知')
    expect(page.locator('#detail-meta')).to_contain_text('SHA-256')
    expect(page.get_by_role('link',name='打开原论文 ↗')).to_have_attribute('href','https://doi.org/10.1016/j.xcrm.2024.101715')
    expect(page.locator('#detail-media img')).to_be_visible()
    page.locator('.zoom-label input').evaluate("(el) => {el.value = 200; el.dispatchEvent(new Event('input'));}")
    expect(page.locator('.zoom-label')).to_contain_text('200%')
    assert page.locator('#detail-media img').evaluate('(img) => img.naturalWidth > 0 && img.style.width==="200%"')
    page.get_by_role('button',name='关闭',exact=True).click()
    expect(page.locator('dialog')).not_to_be_visible()
    page.locator('#filter-category').select_option('extended_data')
    page.locator('#filter-journal').select_option('Nature')
    page.locator('#search').fill('Mitochondrial origins')
    expect(page.locator('.paper')).to_have_count(1)
    expect(page.locator('.figure-card')).to_have_count(10)
    expect(page.locator('#results')).to_contain_text('10 /')
    page.get_by_role('button',name='选择筛选结果').click()
    expect(page.locator('#export')).to_contain_text('(10)')
    with page.expect_download() as download:
        page.locator('#export').click()
    selection=stage/'browser-selection.json'
    download.value.save_as(selection)
    payload=json.loads(selection.read_text(encoding='utf8'))
    assert len(payload['items'])==10 and all(
        x['revision_id']=='pmc:PMC12443607.1' and x['rights_status']['F']=='unknown'
        and (root/x['file_path']).is_file() for x in payload['items'])
    page.locator('#clear-selection').click()
    page.locator('#reset').click()
    page.locator('#filter-source').select_option('office_chart_xml')
    assert page.locator('.paper').count()==1
    expect(page.locator('.figure-card')).to_have_count(4)
    page.locator('.figure-card').first.locator('.figure-image').click()
    expect(page.locator('#detail-media')).to_contain_text('预览不可用')
    expect(page.locator('#detail-meta')).to_contain_text('幻灯片')
    expect(page.locator('#detail-meta')).to_contain_text('office_chart_xml')
    page.get_by_role('button',name='关闭',exact=True).click()
    page.locator('#reset').click()
    page.locator('#filter-version').select_option('author_manuscript')
    expect(page.locator('.paper')).to_have_count(1)
    expect(page.locator('.paper')).to_contain_text('作者稿')
    page.locator('#reset').click()
    page.locator('#filter-category').select_option('graphical_abstract')
    page.locator('#filter-status').select_option('candidate_needs_review')
    expect(page.locator('.paper[data-revision="pmc:PMC11130144.1"]')).to_be_visible()
    page.locator('#reset').click()
    audit=page.locator('.paper[data-revision="pmc:PMC13046474.1"] .audit')
    expect(audit).to_be_visible()
    audit.locator('summary').click()
    expect(audit.locator('.audit-row')).to_have_count(15)
    assert not events, events
    assert all(u.startswith(('file:','blob:')) for u in requests), requests
    browser.close()
print('Edge file:// offline, filters, preview/zoom, peer records, selection and audit passed')
