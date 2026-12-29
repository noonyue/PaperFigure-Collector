from document_asset_extractor import office_assets

NS = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def rel(target):
    return f'<Relationships><Relationship Id="r1" Target="{target}"/></Relationships>'.encode()


def test_docx_resolves_inline_location_and_caption():
    files = {
        "word/document.xml": f'<doc {NS}><p><blip r:embed="r1"/></p><p><t>Figure S1. Full caption.</t></p></doc>'.encode(),
        "word/_rels/document.xml.rels": rel("media/image.png"),
        "word/media/image.png": b"sample",
        "word/media/logo.png": b"unreferenced",
    }
    asset, = office_assets(files, ".docx")
    assert "paragraph 1" in asset["locator"]
    assert asset["caption"].text == "Figure S1. Full caption."


def test_xlsx_resolves_worksheet_anchor_and_chart():
    files = {
        "xl/workbook.xml": f'<wb {NS}><sheet name="Results" r:id="r1"/></wb>'.encode(),
        "xl/_rels/workbook.xml.rels": rel("worksheets/sheet1.xml"),
        "xl/worksheets/sheet1.xml": f'<sheet {NS}><drawing r:id="r1"/></sheet>'.encode(),
        "xl/worksheets/_rels/sheet1.xml.rels": rel("../drawings/drawing1.xml"),
        "xl/drawings/drawing1.xml": f'<root {NS}><anchor><from><row>2</row><col>1</col></from><chart r:id="r1"/></anchor></root>'.encode(),
        "xl/drawings/_rels/drawing1.xml.rels": rel("../charts/chart1.xml"),
        "xl/charts/chart1.xml": b"<chart/>",
    }
    asset, = office_assets(files, ".xlsx")
    assert "Results, R3C2" in asset["locator"]
    assert asset["method"] == "office_chart_xml"
    files["xl/drawings/drawing1.xml"] = files["xl/drawings/drawing1.xml"].replace(b'<chart r:id', b'<blip r:embed')
    files["xl/drawings/_rels/drawing1.xml.rels"] = rel("../media/image.png")
    files["xl/media/image.png"] = b"sample"
    image, = office_assets(files, ".xlsx")
    assert image["method"] == "office_media"


def test_pptx_slide_number_uses_presentation_order():
    files = {
        "ppt/presentation.xml": f'<p {NS}><sldId r:id="r1"/></p>'.encode(),
        "ppt/_rels/presentation.xml.rels": rel("slides/slide5.xml"),
        "ppt/slides/slide5.xml": f'<s {NS}><blip r:embed="r1"/></s>'.encode(),
        "ppt/slides/_rels/slide5.xml.rels": rel("../media/image.png"),
        "ppt/media/image.png": b"sample",
    }
    asset, = office_assets(files, ".pptx")
    assert "slide 1 (ppt/slides/slide5.xml)" in asset["locator"]
    assert asset["caption"] is None
