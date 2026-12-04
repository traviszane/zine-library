"""Read the published library (library/zines/*.json): counts, shuffle and search.

Only publishable zines count: no flags, or flags a human cleared with review.approved = true.
The site's JavaScript applies the same rules to data/catalog.json.
"""

from __future__ import annotations

import json
import random
from collections import Counter
from pathlib import Path

from . import geo
from .config import Config, load_config


def load_all(path: Path) -> list[dict]:
    if not path.is_dir():
        return []
    return [json.loads(p.read_text()) for p in sorted(path.glob("*.json"))]


def blocking_flags(z: dict, config: Config | None = None) -> list[str]:
    """Flags that hold a zine back. [publish].non_blocking_flags in config.toml lists flag
    prefixes the owner chose to publish anyway (e.g. printed contact addresses)."""
    config = config or load_config()
    skip = tuple(config.section("publish").get("non_blocking_flags", []))
    return [f for f in z.get("flags", []) if not (skip and f.startswith(skip))]


def publishable(z: dict, config: Config | None = None) -> bool:
    """Published when it passed the owner's screen (hate speech, right-wing politics) and has no
    blocking flags, or a human approved its flags."""
    if not z.get("processing", {}).get("screen"):
        return False
    return bool(z.get("review", {}).get("approved")) or not blocking_flags(z, config)


def published(config: Config | None = None) -> list[dict]:
    config = config or load_config()
    return [z for z in load_all(config.path("library")) if publishable(z, config)]


def language_counts(zines: list[dict], targets: list[str]) -> list[dict]:
    """Per reader language: originals in that language plus AI translations into it."""
    rows = []
    for lang in targets:
        originals = sum(1 for z in zines if z.get("original_language") == lang)
        translations = sum(1 for z in zines if z.get("original_language") != lang and lang in z.get("languages", []))
        rows.append({"code": lang, "name": geo.ENDONYMS.get(lang, lang), "english_name": geo.ENGLISH_NAMES.get(lang, lang),
                     "count": originals + translations, "originals": originals, "translations": translations})
    return rows


def matches(z: dict, language: str, topic: str | None = None, vibe: str | None = None) -> bool:
    if language not in z.get("languages", []) and z.get("original_language") != language:
        return False
    if topic and topic.lower() not in [t.lower() for t in z.get("topics", [])]:
        return False
    if vibe and vibe.lower() not in [v.lower() for v in z.get("vibes", [])]:
        return False
    return True


def shuffle(zines: list[dict], language: str, topic: str | None = None, vibe: str | None = None,
            rng: random.Random | None = None) -> dict | None:
    pool = [z for z in zines if matches(z, language, topic, vibe)]
    return (rng or random).choice(pool) if pool else None


SEARCH_FIELDS = ("title", "maker", "publisher", "collective", "city", "country", "year",
                 "original_language", "id")


def search(zines: list[dict], query: str) -> list[dict]:
    """Every word in the query must match a field: country, city, publisher, language (code or
    name), year, topic, vibe, subject, title or maker. Case- and accent-insensitive."""
    from .daily import _norm

    words = [w for w in _norm(query).split() if w]
    if not words:
        return []
    out = []
    for z in zines:
        lang = z.get("original_language", "")
        hay = [str(z.get(f, "")) for f in SEARCH_FIELDS] + z.get("topics", []) + z.get("vibes", []) \
            + z.get("subjects", []) + [geo.language_name(lang), geo.ENDONYMS.get(lang, "")]
        text = f" {_norm(' '.join(hay))} "
        if all(f" {w} " in text or (len(w) > 3 and w in text) for w in words):
            out.append(z)
    return out


def summary(z: dict, language: str | None = None, site_url: str = "") -> dict:
    """Compact, reader-facing view used by the MCP tools."""
    lang = language if language and language in z.get("about", {}) else "en"
    return {
        "id": z["id"], "title": z["title"], "maker": z.get("maker", ""), "publisher": z.get("publisher", ""),
        "collective": z.get("collective", ""), "city": z.get("city", ""), "country": z.get("country", ""),
        "year": z.get("year", ""), "original_language": z.get("original_language", ""),
        "languages": z.get("languages", []), "topics": z.get("topics", []), "vibes": z.get("vibes", []),
        "page_count": z.get("page_count", 0),
        "description": z.get("description", {}).get(lang, ""), "about": z.get("about", {}).get(lang, ""),
        "about_language": lang, "license": z.get("license", {}).get("name", ""),
        "license_url": z.get("license", {}).get("url", ""), "source_url": z.get("source_url", ""),
        "read_url": f"{site_url}#/z/{z['id']}/{language or lang}" if site_url else "",
    }


def topic_vibe_counts(zines: list[dict]) -> tuple[dict, dict]:
    t = Counter(x for z in zines for x in z.get("topics", []))
    v = Counter(x for z in zines for x in z.get("vibes", []))
    return dict(t.most_common()), dict(v.most_common())
