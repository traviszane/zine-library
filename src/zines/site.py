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
import re
import shutil
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit, urlunsplit

import jsonschema

from . import geo, library
from .config import Config, load_config

FEED_VERSION = 1
ZINE_FIELDS = ("id", "title", "maker", "publisher", "collective", "digitized_by", "city", "country", "year",
               "original_language", "languages", "topics", "vibes", "description", "about",
               "license", "source_url", "manifest_url", "page_count", "pages", "text")


# --- safety: everything that reaches a visitor's browser as a link or image address -------------
# Zine data comes from strangers (Internet Archive uploaders) and from an AI model. Text is always
# shown as text by the site, but URLs become links and image sources, so they must point only
# where we expect: the Internet Archive and Creative Commons, over HTTPS.
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")
IMAGE_PREFIX = "https://iiif.archive.org/"
LICENSE_HOSTS = {"creativecommons.org"}


def safe_license_url(url: str) -> str:
    parts = urlsplit(str(url or "").strip())
    if parts.scheme not in ("http", "https") or parts.hostname not in LICENSE_HOSTS or parts.username or parts.port:
        return ""
    return urlunsplit(("https", parts.hostname, parts.path, parts.query, ""))


def _dim(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 < v < 100000 else None


def safe_zine(z: dict) -> dict | None:
    """A copy of the zine with only safe link/image addresses, or None if it can't be shown safely."""
    zid = str(z.get("id", ""))
    if not SAFE_ID.match(zid) or ".." in zid:
        return None
    pages = []
    for p in z.get("pages") or []:
        image = str(p.get("image", ""))
        parts = urlsplit(image)
        if (not image.startswith(IMAGE_PREFIX) or parts.hostname != "iiif.archive.org" or parts.port
                or parts.username or any(c in image for c in "\"'<>`\\ \n\r\t")):
            return None
        pages.append({**p, "image": image, "width": _dim(p.get("width")), "height": _dim(p.get("height"))})
    lic = dict(z.get("license") or {})
    lic["url"] = safe_license_url(lic.get("url", ""))
    return {**z, "id": zid, "pages": pages, "license": lic,
            "source_url": f"https://archive.org/details/{quote(zid)}",
            "manifest_url": f"https://iiif.archive.org/iiif/3/{quote(zid)}/manifest.json"}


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
    unsafe = [z.get("id") for z in zines if safe_zine(z) is None]
    if unsafe:
        print(f"skipped (unsafe ids or image addresses): {', '.join(map(str, unsafe))}")
    zines = [s for z in zines if (s := safe_zine(z)) is not None]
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
