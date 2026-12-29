"""Editable terminology and ordered protection of scientific literals."""

from __future__ import annotations
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import json
from collections import Counter
import re
import yaml

MARKER = re.compile(r"⟦PFC_\d{6}⟧")
# Ordered longest scientific spans win. No numeric normalization is performed.
LITERALS = re.compile(
    r"(?:\b[PpNn]\b\s*[=<>≤≥]\s*[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+−]?\d+|\s*[×x]\s*10\s*(?:\^?\s*[-−]?\d+))?(?:\s*[–—]\s*\d+(?:\.\d+)?)?)"
    r"|(?:\[[\d,\s–—−-]+\])"
    r"|(?:\(\s*[A-Za-z](?:(?:\s*[–—-]\s*|\s+and\s+)[A-Za-z])?\s*\))"
    r"|(?:(?<!\w)[A-Za-z]\s*[–—-]\s*[A-Za-z](?!\w))"
    r"|(?:(?<!['’])(?<![A-Za-z]\.)(?<!\w)[a-z](?:\s*[–—-]\s*[a-z])?(?=\s*[,.:]\s))"
    r"|(?:\b(?:Homo|Mus|Rattus|Danio|Drosophila|Caenorhabditis|Escherichia|Saccharomyces|Arabidopsis)\s+(?!(?:are|is|was|were|brains?|genes|glia|neurons?|cells?|flies|show|shows|have|has|with|and|the)\b)[a-z]{3,}\b)"
    r"|(?:\b(?:[A-Z][A-Za-z]*\d[A-Za-z0-9_]*(?:\.\d+[A-Za-z0-9_]*)*(?:-[A-Z0-9][A-Za-z0-9_]*)*|[A-Z]{2,}[A-Za-z0-9_]*(?:-[A-Z0-9][A-Za-z0-9_]*)*)\b)"
    r"|(?:[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?(?:\s*[–—]\s*\d+(?:\.\d+)?)?(?:\s*[±×]\s*[-+]?\d+(?:\.\d+)?)?(?:\s*(?:μm|µm|nm|mm|cm|μM|µM|mM|nM|pM|μg|µg|mg|kg|mL|ml|μL|µL|Hz|kHz|MHz|ms|min|mol|s|h|d|%|°C|K|a\.u\.)(?![A-Za-z])(?:[/·]\w+)?)?)"
    r"|[α-ωΑ-Ω±×÷≤≥≠≈∞∑∫√+*/=<>−]"
)


@dataclass(frozen=True)
class ProtectedToken:
    marker: str
    original: str
    target: str


class ScientificGlossary:
    def __init__(
        self, path: Path | None = None, *, version="1.0", terms=None, protected=None
    ):
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) if path else {}
        data = data or {}
        self.terms = data.get("terms", terms or [])
        self.protected = data.get(
            "protected",
            protected
            or [
                "DRP1",
                "MFN1",
                "MFN2",
                "OPA1",
                "PINK1",
                "Parkin",
                "rotenone",
                "DMSO",
                "Homo sapiens",
                "Mus musculus",
            ],
        )
        self.version = str(data.get("version", version))
        self.fingerprint = (
            self.version
            + "+"
            + sha256(
                json.dumps(
                    {"terms": self.terms, "protected": self.protected},
                    sort_keys=True,
                    ensure_ascii=False,
                ).encode()
            ).hexdigest()[:16]
        )

    def protect(self, text: str, target: str):
        if MARKER.search(text):
            raise ValueError("Reserved protection marker in source")
        spans = []
        for match in LITERALS.finditer(text):
            spans.append((match.start(), match.end(), match[0], 0))
        for value in self.protected:
            for match in re.finditer(
                r"(?<![A-Za-z0-9])" + re.escape(value) + r"(?![A-Za-z0-9])", text
            ):
                spans.append((match.start(), match.end(), match[0], 1))
        for term in self.terms:
            source, target_text = (
                (term["en"], term["zh"])
                if target == "zh-CN"
                else (term["zh"], term["en"])
            )
            for match in re.finditer(
                re.escape(source), text, flags=re.I if target == "zh-CN" else 0
            ):
                spans.append((match.start(), match.end(), target_text, 2))
        # Prefer the earliest full scientific span; at the same start, prefer longest.
        spans.sort(key=lambda x: (x[0], -(x[1] - x[0]), x[3]))
        output = []
        tokens = []
        cursor = 0
        for start, end, replacement, _ in spans:
            if start < cursor:
                continue
            marker = f"⟦PFC_{len(tokens):06d}⟧"
            output.extend((text[cursor:start], marker))
            tokens.append(ProtectedToken(marker, text[start:end], replacement))
            cursor = end
        output.append(text[cursor:])
        return "".join(output), tokens

    @staticmethod
    def restore(translated: str, tokens: list[ProtectedToken]):
        expected = [x.marker for x in tokens]
        found = MARKER.findall(translated)
        if Counter(found) != Counter(expected):
            raise ValueError("Protected token missing or duplicated")
        panel = lambda t: bool(
            re.fullmatch(
                r"\(\s*[A-Za-z](?:(?:\s*[–—-]\s*|\s+and\s+)[A-Za-z])?\s*\)|[A-Za-z]\s*[–—-]\s*[A-Za-z]|[a-z]",
                t.original,
            )
        )
        panel_markers = [t.marker for t in tokens if panel(t)]
        if [x for x in found if x in panel_markers] != panel_markers:
            raise ValueError("Figure panel order changed")
        for item in tokens:
            translated = translated.replace(item.marker, item.target)
        return translated


def encode_translation(translated: str, tokens, *, source_text=None):
    """Turn a trusted-format file candidate into the same protected provider contract."""
    spans = []

    # Long values are allocated first, so a bare number cannot consume part of a gene or unit.
    # Chinese and English can reorder nouns; only explicit Figure panel order is fixed.
    def panel_token(item):
        return bool(
            re.fullmatch(
                r"\(\s*[A-Za-z](?:(?:\s*[–—-]\s*|\s+and\s+)[A-Za-z])?\s*\)|[A-Za-z]\s*[–—-]\s*[A-Za-z]|[a-z]",
                item.original,
            )
        )

    # Reserve scientific values first. Locate panels as an ordered subsequence instead
    # of greedily assigning repeated letters inside later cross-references.
    ordered = sorted(
        (t for t in tokens if not panel_token(t)), key=lambda t: -len(t.target)
    )
    ordered += [t for t in tokens if panel_token(t)]
    panel_cursor = 0
    for item in ordered:
        pattern = re.escape(item.target)
        panel = re.fullmatch(
            r"\(\s*([A-Za-z])(?:\s*(and|[–—-])\s*([A-Za-z]))?\s*\)", item.target
        )
        if panel:
            separator = r"(?:and|和|及|、)" if panel[2] == "and" else r"[–—-]"
            middle = (r"\s*" + separator + r"\s*" + panel[3]) if panel[3] else ""
            pattern = r"[\(（]\s*" + panel[1] + middle + r"\s*[\)）]"
        elif re.search(r"\d", item.target) and re.search(r"\s", item.target):
            # Canonicalize typographic spacing only; retain the source values and units.
            pattern = r"\s*".join(re.escape(x) for x in item.target.split())
        if re.fullmatch(r"[A-Za-z]", item.target):
            pattern = r"(?<![A-Za-z0-9])" + pattern + r"(?![A-Za-z0-9])"
        elif re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]+", item.target):
            pattern = r"(?<![A-Za-z0-9_])" + pattern + r"(?![A-Za-z0-9_])"
        for match in re.finditer(pattern, translated):
            if panel_token(item) and match.start() < panel_cursor:
                continue
            if not any(
                match.start() < end and match.end() > start for start, end, _ in spans
            ):
                spans.append((match.start(), match.end(), item.marker))
                if panel_token(item):
                    panel_cursor = match.end()
                break
        else:
            raise ValueError(
                "Translation candidate omitted a protected literal or glossary term"
            )
    # Every explicit candidate panel must be consumed. An extra leading label
    # cannot be skipped and then rescued by a later cross-reference.
    residue = list(translated)
    for start, end, _ in spans:
        residue[start:end] = "■" * (end - start)
    residue = "".join(residue)

    def source_accounts(labels):
        if source_text is None:
            return False
        free = lambda value: Counter(
            re.findall(r"(?<![A-Za-z0-9])([A-Za-z])(?![A-Za-z0-9])", value)
        )
        original_counts, candidate_counts = free(source_text), free(translated)
        return all(
            candidate_counts[label] <= original_counts[label]
            for label in labels
            if label
        )

    if source_text is not None:
        marker_pattern = (
            r"[\(（]\s*([A-Za-z])(?:\s*(and|和|及|、|[–—-])\s*([A-Za-z]))?\s*[\)）]"
        )
        first_source = re.search(marker_pattern, source_text)
        first_candidate = re.search(marker_pattern, translated)
        # An initial A panel/group cannot be replaced by a later B cross-reference.
        if first_source and first_source[1] in {"a", "A"} and first_candidate:
            if first_source[1] != first_candidate[1]:
                raise ValueError("Initial Figure panel changed")
    panel_names = {t.original.strip("() ").strip() for t in tokens if panel_token(t)}
    statistical_variables = {
        t.original[0].lower()
        for t in tokens
        if re.match(r"[nNpPrR]\s*[=<>≤≥]", t.original)
    }
    extra_parentheses = list(
        re.finditer(
            r"[\(（]\s*([A-Za-z])(?:\s*(?:and|和|及|、|[–—-])\s*([A-Za-z]))?\s*[\)）]",
            residue,
        )
    )
    if any(
        m[2] or m[1] in panel_names or m[1].lower() not in statistical_variables
        for m in extra_parentheses
    ):
        if not source_accounts([m[k] for m in extra_parentheses for k in (1, 2)]):
            raise ValueError("Unexpected or duplicated Figure panel marker")
    extra_headings = list(
        re.finditer(
            r"(?<![A-Za-z]\.)(?<![A-Za-z0-9])([a-z])\s*[,.:，：、](?:\s+|(?=[\u3400-\u9fff]))",
            residue,
        )
    )
    if any(m[1] in panel_names for m in extra_headings):
        if not source_accounts([m[1] for m in extra_headings]):
            raise ValueError("Unexpected or duplicated Figure panel heading")
    if re.search(
        r"(?<![A-Za-z0-9])[A-Za-z]\s*[–—-]\s*[A-Za-z](?![A-Za-z0-9])", residue
    ):
        labels = re.findall(
            r"(?<![A-Za-z0-9])([A-Za-z])\s*[–—-]\s*([A-Za-z])(?![A-Za-z0-9])", residue
        )
        if not source_accounts([value for pair in labels for value in pair]):
            raise ValueError("Unexpected or duplicated Figure panel range")
    pieces = []
    cursor = 0
    for start, end, marker in sorted(spans):
        pieces.extend((translated[cursor:start], marker))
        cursor = end
    pieces.append(translated[cursor:])
    return "".join(pieces)
