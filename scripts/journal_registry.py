"""Match confirmed journal identities, title aliases, and explicit series."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import yaml

CONFIG = Path(__file__).resolve().parents[1] / "config"


def key(value: str) -> str:
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold()))


def issn_key(value: str) -> str:
    return str(value).strip().upper().replace("-", "")


class JournalRegistry:
    def __init__(self, path: Path = CONFIG / "journals.yaml"):
        self.entries = yaml.safe_load(path.read_text(encoding="utf8"))["journals"]
        self.issns = {issn_key(code): name for name, row in self.entries.items() for code in row.get("issn", [])}
        self.names = {key(alias): name for name, row in self.entries.items()
                      for alias in [name, *row.get("aliases", [])]}

    def expand(self, terms: list[str]) -> set[str]:
        values = set()
        for term in terms:
            if term.startswith("series:"):
                family = term.split(":", 1)[1]
                matches = {name for name, row in self.entries.items()
                           if row.get("series", "").casefold() == family.casefold()}
                if not matches:
                    raise ValueError(f"Unknown journal series: {family}")
                values |= matches
            else:
                values.add(self.issns.get(issn_key(term)) or self.names.get(key(term)) or term)
        return values

    def identity(self, title: str, codes: list[str]) -> tuple[str, str]:
        by_issn = {self.issns[issn_key(code)] for code in codes if issn_key(code) in self.issns}
        by_title = self.names.get(key(title))
        if len(by_issn) > 1 or (by_title and by_issn and by_title not in by_issn):
            return title, "conflicting_issn"
        if by_issn:
            return by_issn.pop(), "issn"
        if by_title and codes and not any(
                issn_key(code) in {issn_key(x) for x in self.entries[by_title].get("issn", [])}
                for code in codes):
            return title, "conflicting_issn"
        return by_title or title, "title" if title else "unknown"

    def matches(self, terms: list[str], title: str, codes: list[str]) -> tuple[bool, str, str]:
        name, basis = self.identity(title, codes)
        target = self.expand(terms)
        return (basis != "conflicting_issn" and
                (any(key(name) == key(term) for term in target) or
                 any(issn_key(term) in {issn_key(code) for code in codes} for term in target))), name, basis
