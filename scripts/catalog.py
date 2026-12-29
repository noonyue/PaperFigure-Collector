"""Index extractor results, local JATS and PaperFigure archives without copying images."""
import argparse
import csv
import json
import re
from pathlib import Path

from lxml import etree

FIELDS = ("title", "journal", "year", "doi", "category", "label", "caption",
          "source", "locator", "image_ref", "local_file", "method", "status",
          "note", "license", "evidence")
GA = re.compile(r"^(?:graphical abstract|visual abstract|图形摘要|图文摘要|可视化摘要)(?:$|[.:\s：。–—-])", re.I)


def local_file(folder, value):
    """Resolve only existing local assets inside the supplied evidence directory."""
    if not value or re.match(r"^[a-z]+://", value, re.I) or str(value).startswith(("//", "\\", "data:")):
        return ""
    path = Path(value)
    if path.drive and path.drive != folder.drive:
        return ""
    path = (folder / path).resolve()
    return str(path) if path.is_relative_to(folder) and path.is_file() else ""


def extractor_type(data):
    if not isinstance(data, dict) or not isinstance(data.get("figures"), list):
        return None
    if "revision" in data or "metadata" in data:
        return None
    if data.get("kind") in ("pdf", "html") and data.get("source"):
        return "figure-extractor"
    if data.get("input") and isinstance(data.get("candidates"), list):
        return "paperfig"
    return None


def records(path, data=None):
    if data is None:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    kind = extractor_type(data)
    if not kind:
        yield from archive_rows(path)
    elif kind == "figure-extractor":
        for fig in data["figures"]:
            if fig.get("kind") == "table" or fig.get("format") == "markdown":
                continue
            yield dict(source=data.get("base_url") or data["source"],
                       label=fig.get("label"), caption=fig.get("caption"),
                       image_ref=fig.get("image_url"), locator=fig.get("page"),
                       local_file=local_file(path.parent, fig.get("output")),
                       method="PDF裁图" if data["kind"] == "pdf" else "HTML素材",
                       status=fig["status"], note=" | ".join(fig.get("quality_reasons") or []))
    else:
        for number, item in enumerate(data["figures"] + data["candidates"]):
            proof = next(iter(item["provenance"]), {})
            yield dict(source=data["input"], label=item.get("fig_id"),
                       caption=item.get("caption"), locator=proof.get("locator"),
                       image_ref=item.get("original_file"), method=item["source_type"],
                       local_file=local_file(path.parent, item.get("output_file")),
                       status="verified" if (item.get("verified") is True and
                                             number < len(data["figures"])) else "candidate",
                       note=item.get("candidate_reason"))


def archive_rows(path):
    from gallery_data import read_source
    from records import file_sha256

    source = read_source(path)
    md, inv = source.metadata, source.inventory
    rev = inv.revision
    assets = {}
    for asset in inv.assets:
        assets.setdefault(asset.figure_id, []).append(asset)
    for fig in inv.figures:
        for asset in assets.get(fig.figure_id, [None]):
            local = local_file(source.root, asset.file_path) if asset else ""
            status = asset.status if asset else fig.detection_status
            if local and asset.sha256 and file_sha256(Path(local)) != asset.sha256.lower():
                status = "sha256-mismatch"
            elif not local and status == "downloaded":
                status = "missing-file"
            yield dict(title=md.get("title"), journal=rev.journal,
                       year=(rev.publication_date or "")[:4] or md.get("year"),
                       doi=rev.doi, category=fig.category, label=fig.source_label,
                       caption=fig.caption, source=rev.source_url or rev.source_id,
                       locator=fig.source_locator, local_file=local, status=status,
                       method=asset.acquisition_method if asset else fig.label_source,
                       image_ref=(asset.source_url or asset.source_reference) if asset else None,
                       license=md.get("license_url") or md.get("license_code"))


def jats(path):
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    root = etree.fromstring(path.read_bytes(), parser)
    if etree.QName(root).localname != "article":
        raise ValueError(f"Expected one JATS article in {path}")
    for el in root.iter("*"):
        el.tag = etree.QName(el).localname

    def text(node, query):
        return " ".join(node.xpath(f"string(({query})[1])").split())

    meta = root.find("./front/article-meta")
    if meta is None:
        raise ValueError(f"Missing JATS article-meta in {path}")
    info = dict(title=text(meta, "title-group/article-title"),
                journal=text(root, "front/journal-meta//journal-title"),
                year=text(meta, "pub-date/year"),
                doi=text(meta, "article-id[@pub-id-type='doi']"),
                license=text(meta, "permissions/license/@*[local-name()='href']") or
                        text(meta, "permissions/license"), source=str(path))
    for graphic in root.xpath(".//graphic | .//inline-graphic"):
        if graphic.xpath("ancestor::sub-article | ancestor::ref-list"):
            continue
        abstract = graphic.xpath("ancestor::abstract[1]")
        fig = graphic.xpath("ancestor::fig[1]")
        role = ""
        if abstract:
            kind = abstract[0].get("abstract-type", "").lower()
            title = text(abstract[0], "title")
            if kind in {"graphical", "graphical-abstract", "visual-abstract", "visual"} or GA.match(title):
                role = "图形摘要"
            elif kind == "toc":
                role = "目录图"
        if not role and not fig:
            continue
        node = fig[0] if fig else abstract[0]
        ref = text(graphic, "@*[local-name()='href']")
        local = local_file(path.parent, ref)
        yield dict(**info, category=role, label=text(node, "label") or text(node, "title"),
                   caption=text(node, "caption"), locator=root.getroottree().getpath(graphic),
                   image_ref=ref, local_file=local, method="JATS",
                   status="linked" if local else "reference-only")


def safe_cell(value):
    s = "" if value is None else str(value)
    return "'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("inputs", type=Path, nargs="+")
    cli.add_argument("--out", type=Path, required=True, help="New CSV path")
    args = cli.parse_args()
    rows = []
    for path in dict.fromkeys(p.resolve(strict=True) for p in args.inputs):
        if path.suffix.lower() in {".xml", ".nxml"}:
            stream = jats(path)
        elif path.suffix.lower() == ".json":
            stream = records(path)
        else:
            cli.error(f"Unsupported input: {path}")
        for row in stream:
            if not row.get("category"):
                marked = any(GA.match(row.get(k) or "") for k in ("label", "caption"))
                row["category"] = "图形摘要候选" if marked else "待分类"
            if not row["local_file"] and row["status"] in {"verified", "ok"}:
                row["status"] = "missing-file"
            rows.append(dict(row, evidence=str(path)))
    if not rows:
        cli.error("No indexed figures. Check source files and extraction status.")
    with args.out.open("x", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(FIELDS)
        writer.writerows([safe_cell(r.get(k)) for k in FIELDS] for r in rows)
    print(f"{len(rows)} evidence rows, {sum(bool(r['local_file']) for r in rows)} with local files")


if __name__ == "__main__":
    main()
