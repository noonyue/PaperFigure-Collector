"""Match only explicit labels and retain geometry and text used as evidence."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

LABEL = re.compile(
    r"^\s*(?:(?P<ed>extended\s+data)\s+|(?P<sup>(?:supplement(?:ary|al)|additional))\s+)?"
    r"fig(?:ure)?\.?\s+(?P<series>s\s*)?(?P<number>[0-9]+)"
    r"(?P<first>[a-z])?(?:\s*[-–—]\s*(?:s?\d+\s*)?(?P<last>[a-z]))?"
    r"(?=[\s:.)–—-]|$)", re.I,
)


SERIES_FIRST = re.compile(r"^\s*S(?P<number>[0-9]+)\s+fig(?:ure)?\.?(?=[\s:.)–—-]|$)", re.I)


@dataclass(frozen=True)
class Caption:
    category: str
    label: str
    raw_label: str
    panels: tuple[str, ...]
    text: str
    source: str
    page: int | None = None
    box: tuple | None = None


def parse(text: str, source: str, page=None, box=None) -> Caption | None:
    series_first = SERIES_FIRST.match(text)
    if series_first:
        return Caption("supplementary", f"s{int(series_first['number'])}",
                       series_first[0].strip(), (), text.strip(), source, page, box)
    match = LABEL.match(text)
    if not match or not any(match[k] for k in ("ed", "sup", "series")):
        return None
    category = "extended_data" if match["ed"] else "supplementary"
    number = str(int(match["number"]))
    first, last = (match[k].lower() if match[k] else None for k in ("first", "last"))
    panels = (first,) if first else ()
    if first and last and first <= last:
        panels = tuple(chr(n) for n in range(ord(first), ord(last) + 1))
    return Caption(category, ("s" if category == "supplementary" else "") + number,
                   match[0].strip(), panels, text.strip(), source, page, box)


def pdf_captions(pages: list[list[tuple]]) -> list[Caption]:
    """Keep PDF columns separate. Join only explicitly marked continuations."""
    output = []
    for n, blocks in enumerate(pages, 1):
        blocks = sorted(blocks, key=lambda b: (b[1], b[0]))
        for block in blocks:
            text = block[4].strip()
            continuation = re.search(r"\(\s*continued\s*\)", text, re.I)
            caption = parse(text, f"PDF page {n} text block {block[:4]}", n, tuple(block[:4]))
            if not caption:
                continue
            last = block
            lines = [text]
            for following in blocks:
                if following[1] <= block[1] or abs(following[0] - block[0]) > 14:
                    continue
                if not -2 <= following[1] - last[3] <= 8:
                    break
                line = following[4].strip()
                if not line or (LABEL.match(line) or SERIES_FIRST.match(line)) or re.match(r"(?i)(?:table|supplementary table|methods)\b", line):
                    break
                lines.append(line)
                last = following
            caption = replace(caption, text="\n".join(lines))
            previous = [i for i, row in enumerate(output) if row.page == n - 1 and
                        (row.category, row.label) == (caption.category, caption.label)]
            if continuation and len(previous) == 1:
                index = previous[0]
                row = output[index]
                output[index] = replace(row, text=row.text + "\n" + caption.text,
                                        source=row.source + " + " + caption.source)
            else:
                output.append(caption)
    return output


def match_pdf(captions: list[Caption], page: int, box: tuple) -> Caption | None:
    """Use the closest caption below the object in the same horizontal band."""
    matches = []
    for caption in captions:
        if caption.page != page or caption.box is None:
            continue
        x0, y0, x1, _ = caption.box
        overlap = min(x1, box[2]) - max(x0, box[0])
        gap = y0 - box[3]
        # Blank leading lines can push a PDF text block into the graphic by a few points.
        if overlap >= .5 * min(x1 - x0, box[2] - box[0]) and -10 <= gap <= 90 and caption.box[3] > box[3]:
            matches.append(caption)
    return matches[0] if len(matches) == 1 else None
