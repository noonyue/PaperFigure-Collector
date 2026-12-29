"""PDF image objects, vector regions, and explicitly requested raster derivatives."""
from __future__ import annotations

from hashlib import sha256

import pymupdf

from supplementary_caption_matcher import match_pdf, pdf_captions


def tile_captions(images: list[dict], captions: list, page: int) -> dict:
    """Propagate a unique candidate label over tightly aligned vertical image strips."""
    result = {}
    boxes = sorted((tuple(img["bbox"]) for img in images if img["xref"]), key=lambda box: box[1])
    bands = []
    for box in boxes:
        aligned = [band for band in bands if abs(box[0] - band[-1][0]) <= .5
                   and abs(box[2] - band[-1][2]) <= .5 and abs(box[1] - band[-1][3]) <= .5]
        if len(aligned) == 1:
            aligned[0].append(box)
        else:
            bands.append([box])
    for band in bands:
        if len(band) < 3:
            continue
        combined = (band[0][0], band[0][1], band[0][2], band[-1][3])
        caption = match_pdf(captions, page, combined)
        individual = {match_pdf(captions, page, box) for box in band}
        if caption and not (individual - {None, caption}):
            result.update(dict.fromkeys(band, caption))
    return result


def pdf_assets(raw: bytes, *, crops: dict[int, list[tuple]] | None = None,
               dpi: int = 144, render_fallback: bool = False,
               max_pages: int = 200, max_objects: int = 1000):
    if not 72 <= dpi <= 300:
        raise ValueError("Rendering DPI must be between 72 and 300")
    with pymupdf.open(stream=raw, filetype="pdf") as doc:
        if doc.needs_pass or not 0 < len(doc) <= max_pages:
            raise ValueError("Encrypted PDF or PDF page count outside limit")
        if set(crops or {}) - set(range(1, len(doc) + 1)):
            raise ValueError("Crop page out of range")
        captions = pdf_captions([page.get_text("blocks", flags=pymupdf.TEXTFLAGS_BLOCKS & ~pymupdf.TEXT_PRESERVE_IMAGES)
                                 for page in doc])
        cache = {}
        for page in doc:
            number = page.number + 1
            images = page.get_image_info(xrefs=True)
            drawings = page.get_drawings()
            if len(images) + len(drawings) > max_objects:
                raise ValueError("PDF page object limit")
            tile_matches = tile_captions(images, captions, number)
            count = 0
            for image in images:
                xref = image["xref"]
                box = tuple(image["bbox"])
                placement = dict(page=number, xref=xref or None, bbox=box, colorspace=image["cs-name"],
                                 width=image["width"], height=image["height"], unit="px")
                if not xref:
                    yield dict(method="pdf_inline_unresolved", locator=f"page {number}, inline image",
                               **placement)
                    continue
                if xref not in cache:
                    item = doc.extract_image(xref) or {}
                    stream = doc.xref_stream_raw(xref)
                    mask = item.get("smask")
                    mask_buf = doc.xref_stream_raw(mask) if mask else None
                    cache[xref] = dict(data=item.get("image"), format=item.get("ext"),
                                       object_sha256=sha256(stream).hexdigest() if stream else None,
                                       alpha=bool(mask or item.get("has-mask")), mask_xref=mask or None,
                                       mask_sha256=sha256(mask_buf).hexdigest() if mask_buf else None)
                yield dict(method="pdf_embedded", locator=f"page {number}, xref {xref}",
                           caption=tile_matches.get(box) or match_pdf(captions, number, box),
                           **placement, **cache[xref])
                count += bool(cache[xref]["data"])
            # A clipped PDF preserves page graphics together with their PDF resources.
            # Bounding boxes are candidates because a vector path can also be decoration.
            for rect in page.cluster_drawings(drawings=drawings) if drawings else ():
                rect = pymupdf.Rect(rect) & (page.rect * page.derotation_matrix)
                if rect.is_empty or rect.get_area() < 16:
                    continue
                with pymupdf.open() as out:
                    target = out.new_page(width=rect.width, height=rect.height)
                    target.show_pdf_page(target.rect, doc, page.number, clip=rect * page.rotation_matrix)
                    data = out.tobytes(garbage=4, no_new_id=True)
                box = tuple(rect)
                yield dict(data=data, format="pdf", method="pdf_vector_region",
                           page=number, bbox=box, locator=f"page {number}, vector region",
                           width=rect.width, height=rect.height, unit="pt",
                           caption=match_pdf(captions, number, box))
                count += 1
            regions = (crops or {}).get(number, [])
            if regions or (render_fallback and not count):
                for coords in regions or [tuple(page.rect)]:
                    requested = pymupdf.Rect(coords)
                    rect = requested & page.rect
                    if rect.is_empty or requested != rect or not rect.is_valid:
                        raise ValueError("Invalid PDF crop coordinates")
                    if rect.get_area() * (dpi / 72)**2 > 16_000_000:
                        raise ValueError("PDF raster pixel limit")
                    raster = page.get_pixmap(dpi=dpi, clip=rect, annots=False)
                    box = tuple(rect * page.derotation_matrix)
                    method = "pdf_crop" if regions else "pdf_page_render"
                    yield dict(data=raster.tobytes("png"), format="png", method=method, page=number,
                               bbox=tuple(rect), coordinate_space="rotated_page", dpi=dpi, unit="px",
                               width=raster.width, height=raster.height,
                               locator=f"page {number}, {method}", caption=match_pdf(captions, number, box))
