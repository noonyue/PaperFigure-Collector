"""Non-blocking source-preserving Chinese/English scientific translation."""

from __future__ import annotations
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
import argparse
from collections import Counter
import json
import os
import re
import sqlite3
import yaml
from bilingual_text import BilingualText, source_digest
from scientific_glossary import ScientificGlossary, MARKER
from translation_cache import TranslationCache
from translation_providers import UnavailableProvider, load_provider


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class TranslationEngine:
    def __init__(self, provider=None, cache=None, glossary=None):
        self.provider = provider or UnavailableProvider()
        self.cache = cache
        self.glossary = glossary or ScientificGlossary()
        self.configuration_issue = None
        self._consecutive_failures = 0

    @classmethod
    def configured(cls, path: Path | None = None):
        base = Path(__file__).resolve().parents[1]
        engine = cls()
        try:
            engine.glossary = ScientificGlossary(
                base / "config/scientific_glossary.yaml"
            )
            path = path or (
                Path(os.environ["PFC_TRANSLATION_CONFIG"])
                if os.environ.get("PFC_TRANSLATION_CONFIG")
                else None
            )
            if path:
                config = (
                    yaml.safe_load(Path(path).read_text(encoding="utf-8-sig")) or {}
                )
                if not isinstance(config, dict):
                    raise ValueError("Configuration must be a mapping")
                provider = config.get("translation", config)
                if not isinstance(provider, dict):
                    raise ValueError("Provider must be a mapping")
                engine.provider = load_provider(provider, Path(path).resolve().parent)
                cache_path = Path(
                    config.get(
                        "cache_path", str(base / "runs/.translation-cache.sqlite")
                    )
                )
                if not cache_path.is_absolute():
                    cache_path = Path(path).resolve().parent / cache_path
                try:
                    engine.cache = TranslationCache(cache_path)
                except (OSError, sqlite3.Error):
                    engine.cache = None
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            sqlite3.Error,
            yaml.YAMLError,
        ):
            engine.provider = UnavailableProvider()
            engine.configuration_issue = "translation_configuration_unavailable"
        return engine

    def translate(self, text: str | None, *, existing=None) -> BilingualText:
        text = "" if text is None else str(text)
        result = replace(
            BilingualText.original(text), glossary_version=self.glossary.fingerprint
        )
        if not text.strip():
            return result
        if result.source_language == "mul":
            left = re.findall(r"\d+(?:\.\d+)?", result.zh_text or "")
            right = re.findall(r"\d+(?:\.\d+)?", result.en_text or "")
            if left != right:
                result = replace(
                    result, issues=(*result.issues, "bilingual_numeric_mismatch")
                )
            return result
        if isinstance(existing, (dict, BilingualText)):
            try:
                prior = (
                    BilingualText.from_dict(existing)
                    if isinstance(existing, dict)
                    else existing
                )
                if (
                    prior.source_sha256 == source_digest(text)
                    and prior.glossary_version == self.glossary.fingerprint
                    and prior.translator_or_model == self.provider.identity
                    and all(
                        s
                        in {
                            "source_original",
                            "machine_translated",
                            "human_reviewed",
                            "not_applicable",
                        }
                        for s in (prior.zh_status, prior.en_status)
                    )
                ):
                    return prior
            except (ValueError, TypeError, KeyError):
                pass
        if result.source_language not in {"en", "zh-CN"}:
            return replace(result, issues=("unsupported_or_unknown_source_language",))
        target = "zh-CN" if result.source_language == "en" else "en"
        field = "zh" if target == "zh-CN" else "en"
        key = TranslationCache.key(
            text, target, self.glossary.fingerprint, self.provider.identity
        )
        if self.cache:
            try:
                cached = self.cache.get(key)
                candidate = (
                    BilingualText.from_dict(cached)
                    if isinstance(cached, dict)
                    else None
                )
                if (
                    candidate
                    and candidate.source_sha256 == source_digest(text)
                    and candidate.translator_or_model == self.provider.identity
                    and candidate.glossary_version == self.glossary.fingerprint
                ):
                    return candidate
            except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
                pass
        if (
            getattr(self.provider, "networked", False)
            and self._consecutive_failures >= 3
        ):
            return replace(
                result,
                translator_or_model=self.provider.identity,
                translation_method=self.provider.method,
                issues=("translation_service_circuit_open",),
            )
        try:
            if self.configuration_issue:
                raise ValueError(self.configuration_issue)
            translated = []
            for piece in re.split(r"(\r?\n[ \t]*(?:\r?\n)?)", text):
                if not piece.strip() or re.fullmatch(r"\r?\n[ \t]*(?:\r?\n)?", piece):
                    translated.append(piece)
                    continue
                masked, tokens = self.glossary.protect(piece, target)
                answer = self.provider.translate(
                    masked,
                    target,
                    source_text=piece,
                    source_language=result.source_language,
                    tokens=tokens,
                )
                if not isinstance(answer, str) or not answer.strip():
                    raise ValueError("empty_translation")
                # Check scripts on natural prose, allowing units and pure scientific symbols.
                prose = MARKER.sub("", masked)
                if (
                    target == "zh-CN"
                    and re.search(r"[A-Za-z]{3,}", prose)
                    and not re.search(r"[\u3400-\u9fff]", answer)
                ):
                    raise ValueError("wrong_target_language")
                if target == "en" and re.search(r"[\u3400-\u9fff]", answer):
                    raise ValueError("wrong_target_language")
                answer = self.glossary.restore(answer, tokens)
                if Counter(re.findall(r"\d+(?:\.\d+)?", answer)) != Counter(
                    re.findall(r"\d+(?:\.\d+)?", piece)
                ):
                    raise ValueError("numeric_sequence_changed")
                if "\n" in answer:
                    raise ValueError("paragraph_structure_changed")
                translated.append(answer)
            result = replace(
                result,
                **{
                    field + "_text": "".join(translated),
                    field + "_status": "machine_translated",
                },
                translation_method=self.provider.method,
                translator_or_model=self.provider.identity,
                translated_at=timestamp(),
            )
        except Exception as error:
            if getattr(self.provider, "networked", False):
                self._consecutive_failures += 1
            # Optional external translation cannot prevent archiving or previewing images.
            # Stable type-only issue codes keep response bodies and credentials out of artifacts.
            return replace(
                result,
                translation_method=self.provider.method,
                translator_or_model=self.provider.identity,
                issues=("translation_pending:" + type(error).__name__,),
            )
        self._consecutive_failures = 0
        if self.cache:
            try:
                self.cache.put(key, result.to_dict())
            except (OSError, ValueError, TypeError, sqlite3.Error):
                result = replace(
                    result,
                    issues=(*result.issues, "translation_cache_write_unavailable"),
                )
        return result


def main():
    parser = argparse.ArgumentParser(
        description="生成双语伴随数据 / Generate bilingual companion records"
    )
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error("保留原文 / Input and output must differ")
    data = json.loads(args.input.read_text(encoding="utf-8-sig"))
    engine = TranslationEngine.configured(args.config)
    rows = data.get("records", data.get("texts", []))
    for row in rows:
        row["bilingual"] = engine.translate(
            row["original_text"], existing=row.get("bilingual")
        ).to_dict()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print("双语记录 / Bilingual records:", len(rows), args.output)


if __name__ == "__main__":
    main()
