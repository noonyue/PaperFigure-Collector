"""Attach bilingual companions without replacing scientific source fields."""

from translation_engine import TranslationEngine


def enrich_gallery(data, engine=None):
    engine = engine or TranslationEngine.configured()

    def text(value, existing=None):
        return engine.translate(value, existing=existing).to_dict()

    data["bilingual"] = {
        "title": text(data["title"]),
        "errors": [text(x.get("error")) for x in data["errors"]],
    }
    for error in data["errors"]:
        error["bilingual"] = text(error.get("error"))
    data["presentation"] = {
        "default_language": "bilingual",
        "languages": ["zh-CN", "en", "bilingual"],
    }
    for article in data["articles"]:
        previous = (
            article.get("bilingual")
            if isinstance(article.get("bilingual"), dict)
            else {}
        )
        article["bilingual"] = {
            key: text(value, previous.get(key))
            for key, value in {
                "title": article.get("title"),
                "abstract": article.get("abstract"),
                "graphical_abstract_description": article.get("ga_reason"),
                "collection_reason": article.get("collection_reason"),
            }.items()
        }
        for figure in article["figures"]:
            record = figure["record"]
            existing = (
                figure.get("bilingual")
                if isinstance(figure.get("bilingual"), dict)
                else {}
            )
            figure["bilingual"] = {
                "title": text(
                    record.get("title") or record.get("source_label") or "",
                    existing.get("title"),
                ),
                "caption": text(record.get("caption"), existing.get("caption")),
            }
    return data
