"""Build the static site and the public JSON feed into _site/.

  _site/                      copied from site/ (HTML, CSS, JS)
  _site/data/catalog.json     every published zine, short form, plus language counts
  _site/data/zines/<id>.json  one zine: pages (IIIF image services), text per language, About notes
  _site/data/schema/*.json    JSON Schemas for both files; _site/data/README.md documents them

Only publishable zines from library/zines are included (see library.publishable).
Both files are validated against their schemas on every build.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone

import jsonschema

from . import geo, library
from .config import Config, load_config

FEED_VERSION = 1
ZINE_FIELDS = ("id", "title", "maker", "publisher", "collective", "digitized_by", "city", "country", "year",
               "original_language", "languages", "topics", "vibes", "description", "about",
               "license", "source_url", "manifest_url", "page_count", "pages", "text")


def credit(z: dict) -> dict:
    by = z.get("maker") or z.get("publisher") or z.get("collective") or ""
    lic = z.get("license", {})
    sa = " Translations are shared under the same license." if lic.get("share_alike") else ""
    return {
        "by": by,
        "license_name": lic.get("name", ""),
        "license_url": lic.get("url", ""),
        "source_url": z.get("source_url", ""),
        "source_name": "Internet Archive",
        "ai_notice": "Translated by AI; may contain errors.",
        "text": f"{by + '. ' if by else ''}{lic.get('name', '')} ({lic.get('url', '')}). "
                f"Scans: Internet Archive, {z.get('source_url', '')}. Translated by AI; may contain errors.{sa}",
    }


def zine_feed(z: dict) -> dict:
    out = {k: z.get(k) for k in ZINE_FIELDS}
    out["digitized_by"] = z.get("digitized_by") or ""
    out["license"] = {k: z["license"].get(k) for k in ("code", "name", "url", "share_alike")}
    out["credit"] = credit(z)
    out["feed_version"] = FEED_VERSION
    return out


def _ratio(page: dict) -> float:
    """Cover height / width, so the library grid can reserve space before the image loads."""
    w, h = page.get("width") or 0, page.get("height") or 0
    return round(h / w, 3) if w and h else 1.3


def catalog_entry(z: dict) -> dict:
    return {
        "id": z["id"], "title": z["title"], "maker": z.get("maker", ""), "publisher": z.get("publisher", ""),
        "collective": z.get("collective", ""), "city": z.get("city", ""), "country": z.get("country", ""),
        "year": z.get("year", ""), "original_language": z.get("original_language", ""),
        "languages": z.get("languages", []), "topics": z.get("topics", []), "vibes": z.get("vibes", []),
        "description": z.get("description", {}), "page_count": z.get("page_count", 0),
        "cover": z["pages"][0]["image"] if z.get("pages") else "",
        "cover_ratio": _ratio(z["pages"][0]) if z.get("pages") else 1.3,
        "added": (z.get("processing", {}).get("processed_at") or "")[:10],
        "license": {k: z["license"].get(k) for k in ("code", "name", "url")},
        "source_url": z.get("source_url", ""), "path": f"data/zines/{z['id']}.json",
    }


def build(config: Config | None = None, include_held: bool = False) -> dict:
    """include_held=True is for local review only (make preview): held zines are included and
    marked `held`. GitHub Pages always builds without it."""
    config = config or load_config()
    src, out = config.path("site_src"), config.path("site_out")
    schemas = config.path("schemas")
    zines = library.load_all(config.path("library")) if include_held else library.published(config)
    targets = config.section("languages")["targets"]
    cat = config.section("catalog")

    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(src, out)
    (out / "data" / "zines").mkdir(parents=True)
    (out / "data" / "schema").mkdir(parents=True)

    zine_schema = json.loads((schemas / "feed_zine.json").read_text())
    for z in zines:
        doc = zine_feed(z)
        if include_held and not library.publishable(z, config):
            doc["held"] = {"flags": z.get("flags", [])}
        jsonschema.validate(doc, zine_schema)
        (out / "data" / "zines" / f"{z['id']}.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))

    catalog = {
        "feed_version": FEED_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "site": config.section("site").get("url", ""),
        "count": len(zines),
        "languages": library.language_counts(zines, targets),
        "topics": cat.get("topics", []),
        "vibes": cat.get("vibes", []),
        "language_names": {code: geo.language_name(code) for code in {z.get("original_language", "") for z in zines} if code},
        "zines": [catalog_entry(z) for z in zines],
    }
    jsonschema.validate(catalog, json.loads((schemas / "feed_catalog.json").read_text()))
    (out / "data" / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=1))
    for name in ("feed_catalog.json", "feed_zine.json"):
        shutil.copy(schemas / name, out / "data" / "schema" / name)
    doc = config.root / "docs" / "feed.md"
    if doc.is_file():
        shutil.copy(doc, out / "data" / "README.md")
    (out / ".nojekyll").write_text("")
    return {"out": str(out), "zines": len(zines), "languages": {r["code"]: r["count"] for r in catalog["languages"]}}
