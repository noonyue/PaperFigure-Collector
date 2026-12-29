"""Read internal Office media relationships and thematic locations."""
from __future__ import annotations

import posixpath
from pathlib import PurePosixPath

from attachment_inventory import IMAGE_SUFFIXES, xml_root
from supplementary_caption_matcher import parse


def find(node, name):
    return node.xpath(f".//*[local-name()='{name}']")


def relationship_id(node, name):
    return next((value for key, value in node.attrib.items()
                 if key.endswith("}" + name) and "relationships" in key), None)


def relations(files, part):
    directory, base = posixpath.split(part)
    relpath = posixpath.join(directory, "_rels", base + ".rels")
    if relpath not in files:
        return {}
    result = {}
    for node in xml_root(files[relpath]):
        target = node.get("Target", "")
        if not target or node.get("TargetMode", "").casefold() == "external":
            continue
        resolved = posixpath.normpath(target.lstrip("/") if target.startswith("/") else
                                      posixpath.join(directory, target))
        if resolved in files:
            result[node.get("Id")] = resolved
    return result


def candidate(files, path, locator, caption=None):
    suffix = PurePosixPath(path).suffix.lower()
    chart = "/charts/" in path and suffix == ".xml"
    if suffix not in IMAGE_SUFFIXES and not chart:
        return None
    return dict(data=files[path], format=suffix[1:], method="office_chart_xml" if chart else "office_media",
                locator=f"{locator} → {path}", member=path, caption=caption)


def office_assets(files: dict[str, bytes], suffix: str):
    if suffix == ".docx":
        part = "word/document.xml"
        root = xml_root(files[part])
        paragraphs = find(root, "p")
        refs = relations(files, part)
        for index, paragraph in enumerate(paragraphs, 1):
            drawings = find(paragraph, "blip")
            if not drawings:
                continue
            nearby = []
            for i in (index-2, index):
                if 0 <= i < len(paragraphs) and not find(paragraphs[i], "blip"):
                    text = " ".join(n.text or "" for n in find(paragraphs[i], "t"))
                    cap = parse(text, f"{part} paragraph {i+1}")
                    if cap:
                        nearby.append(cap)
            caption = nearby[0] if len(nearby) == 1 else None
            for drawing in drawings:
                target = refs.get(relationship_id(drawing, "embed"))
                if target and (asset := candidate(files, target, f"{part} paragraph {index}", caption)):
                    yield asset
    elif suffix == ".xlsx":
        part = "xl/workbook.xml"
        for sheet in find(xml_root(files[part]), "sheet"):
            sheet_file = relations(files, part).get(relationship_id(sheet, "id"))
            if not sheet_file:
                continue
            links = relations(files, sheet_file)
            for drawing in find(xml_root(files[sheet_file]), "drawing"):
                drawing_file = links.get(relationship_id(drawing, "id"))
                if not drawing_file:
                    continue
                refs = relations(files, drawing_file)
                for index, anchor in enumerate(xml_root(files[drawing_file]), 1):
                    start = find(anchor, "from")
                    coordinate = f"anchor {index}"
                    if start and find(start[0], "row") and find(start[0], "col"):
                        row, col = (int(find(start[0], axis)[0].text)+1 for axis in ("row", "col"))
                        coordinate = f"R{row}C{col}"
                    location = f"worksheet {sheet.get('name')}, {coordinate}"
                    for obj in [*find(anchor, "blip"), *find(anchor, "chart")]:
                        target = refs.get(relationship_id(obj, "embed") or relationship_id(obj, "id"))
                        if target and (asset := candidate(files, target, location)):
                            yield asset
    elif suffix == ".pptx":
        part = "ppt/presentation.xml"
        links = relations(files, part)
        for index, slide in enumerate(find(xml_root(files[part]), "sldId"), 1):
            slide_file = links.get(relationship_id(slide, "id"))
            if not slide_file:
                continue
            refs = relations(files, slide_file)
            root = xml_root(files[slide_file])
            for obj in [*find(root, "blip"), *find(root, "chart")]:
                target = refs.get(relationship_id(obj, "embed") or relationship_id(obj, "id"))
                if target and (asset := candidate(files, target, f"slide {index} ({slide_file})")):
                    yield asset
