"""Additive, source-preserving bilingual text. No changes to legacy records."""

from __future__ import annotations
from dataclasses import asdict, dataclass
from hashlib import sha256
import re

STATUSES = frozenset(
    {
        "source_original",
        "machine_translated",
        "human_reviewed",
        "pending",
        "failed",
        "not_applicable",
    }
)
LANGUAGES = frozenset({"zh-CN", "en", "mul", "und"})


def source_digest(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def detect_language(text: str) -> str:
    """Conservative Chinese/English script heuristic; unsupported scripts stay und."""
    if not text.strip():
        return "und"
    chunks = [x for x in re.split(r"\n\s*\n|\n|\s/\s", text) if x.strip()]
    chinese = any(re.search(r"[\u3400-\u9fff]", x) for x in chunks)
    english = any(
        not re.search(r"[\u3400-\u9fff]", x)
        and len(re.findall(r"[A-Za-z]{2,}", x)) >= 1
        and bool(re.search(r"[a-z]", x))
        for x in chunks
    )
    if chinese:
        return "mul" if english else "zh-CN"
    if re.search(r"[A-Za-z]", text) and not re.search(
        r"[\u0400-\u052f\u0600-\u06ff]", text
    ):
        return "en"
    return "und"


@dataclass(frozen=True, slots=True)
class BilingualText:
    original_text: str
    source_language: str
    zh_text: str | None
    en_text: str | None
    zh_status: str
    en_status: str
    translation_method: str | None
    translator_or_model: str | None
    glossary_version: str | None
    source_sha256: str
    translated_at: str | None
    reviewed_at: str | None
    reviewer: str | None = None
    issues: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(
            self.original_text, str
        ) or self.source_sha256 != source_digest(self.original_text):
            raise ValueError("BilingualText source SHA-256 mismatch")
        if self.source_language not in LANGUAGES or any(
            s not in STATUSES for s in (self.zh_status, self.en_status)
        ):
            raise ValueError("Invalid language or translation status")
        for lang in ("zh", "en"):
            text, status = getattr(self, lang + "_text"), getattr(
                self, lang + "_status"
            )
            if text is not None and not isinstance(text, str):
                raise ValueError("Translation must be text or null")
            if (
                status in {"machine_translated", "human_reviewed", "source_original"}
                and text is None
            ):
                raise ValueError("A completed translation must have text")
            if status == "human_reviewed" and not (self.reviewed_at and self.reviewer):
                raise ValueError(
                    "Human review requires a reviewer and review timestamp"
                )
        if (
            self.source_language == "en"
            and self.en_status == "source_original"
            and self.en_text != self.original_text
        ):
            raise ValueError("English source was changed")
        if (
            self.source_language == "zh-CN"
            and self.zh_status == "source_original"
            and self.zh_text != self.original_text
        ):
            raise ValueError("Chinese source was changed")

    @classmethod
    def original(cls, text: str):
        lang = detect_language(text)
        zh = text if lang == "zh-CN" else None
        en = text if lang == "en" else None
        if lang == "mul":
            chunks = [x for x in re.split(r"\n\s*\n|\n|\s/\s", text) if x.strip()]
            zh = "\n\n".join(x for x in chunks if re.search(r"[\u3400-\u9fff]", x))
            en = "\n\n".join(x for x in chunks if not re.search(r"[\u3400-\u9fff]", x))
        zs = "source_original" if zh is not None else "pending"
        es = "source_original" if en is not None else "pending"
        if not text.strip():
            zs = es = "not_applicable"
        issues = (
            ("mixed_language_requires_consistency_review",) if lang == "mul" else ()
        )
        return cls(
            text,
            lang,
            zh,
            en,
            zs,
            es,
            None,
            None,
            None,
            source_digest(text),
            None,
            None,
            issues=issues,
        )

    @classmethod
    def from_dict(cls, data: dict):
        return cls(**{**data, "issues": tuple(data.get("issues", ()))})

    def to_dict(self):
        return {**asdict(self), "issues": list(self.issues)}
