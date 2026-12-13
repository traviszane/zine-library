import json
import random

import jsonschema

from zines import library, site
from zines.config import load_config

from conftest import REPO

TARGETS = ["en", "es", "pt", "fr", "de", "it", "ja", "zh", "ko", "ar"]


def zine(zid, original="es", languages=None, topics=("Music & Punk",), vibes=("gritty",), flags=(), approved=None, **kw):
    langs = languages if languages is not None else TARGETS
    z = {
        "id": zid, "title": f"Zine {zid}", "maker": "", "publisher": "Ediciones Mugre", "collective": "",
        "city": "Rosario", "country": "Argentina", "year": "1999", "original_language": original,
        "languages": sorted(langs), "topics": list(topics), "vibes": list(vibes),
        "description": {"en": "d"}, "about": {"en": "a"},
        "license": {"code": "by-sa", "name": "CC BY-SA 4.0", "url": "https://creativecommons.org/licenses/by-sa/4.0/", "share_alike": True},
        "source_url": f"https://archive.org/details/{zid}", "manifest_url": "m", "page_count": 1,
        "subjects": ["zines", "anarchism"],
        "pages": [{"n": 1, "label": "0", "image": "https://iiif.archive.org/iiif/3/x%2Fp1.jp2", "width": 10, "height": 14}],
        "text": {lang: ["t"] for lang in langs}, "flags": list(flags),
        "review": {"approved": (not flags) if approved is None else approved, "notes": ""},
        "processing": {"screen": {"hate": {"found": False, "reason": ""}, "right_wing": {"found": False, "reason": ""}}},
    }
    z.update(kw)
    return z


def put(project, *zines):
    d = project / "library" / "zines"
    d.mkdir(parents=True, exist_ok=True)
    for z in zines:
        (d / f"{z['id']}.json").write_text(json.dumps(z))


def test_language_counts_originals_plus_translations():
    zines = [zine("a", "es"), zine("b", "en"), zine("c", "nl", languages=["en", "es"]), zine("d", "ja", languages=["ja"])]
    rows = {r["code"]: r for r in library.language_counts(zines, TARGETS)}
    assert (rows["es"]["count"], rows["es"]["originals"], rows["es"]["translations"]) == (3, 1, 2)
    assert (rows["en"]["count"], rows["en"]["originals"]) == (3, 1)
    assert (rows["ja"]["count"], rows["ja"]["originals"], rows["ja"]["translations"]) == (3, 1, 2)
    assert rows["ko"]["count"] == 2 and rows["es"]["name"] == "Español"


def test_shuffle_filters_by_language_topic_and_vibe():
    zines = [zine("punk", topics=["Music & Punk"], vibes=["gritty"]),
             zine("poems", topics=["Poetry & Lit"], vibes=["dreamy"]),
             zine("ja-only", "ja", languages=["ja"], topics=["Poetry & Lit"], vibes=["dreamy"])]
    rng = random.Random(1)
    for _ in range(30):
        assert library.shuffle(zines, "es", "Poetry & Lit", rng=rng)["id"] == "poems"
        assert library.shuffle(zines, "ja", vibe="DREAMY", rng=rng)["id"] in {"poems", "ja-only"}
        assert library.shuffle(zines, "fr", "Music & Punk", "gritty", rng=rng)["id"] == "punk"
    assert library.shuffle(zines, "fr", "Music & Punk", "dreamy") is None
    assert library.shuffle([zine("x", "nl", languages=["en"])], "es") is None


def test_flagged_zines_are_not_published_until_approved(project):
    put(project, zine("ok"), zine("held", flags=["content: explicit"]), zine("cleared", flags=["license: ported"], approved=True))
    assert sorted(z["id"] for z in library.published(load_config())) == ["cleared", "ok"]


def test_search_by_fields():
    zines = [zine("a", city="Rosario", year="1999"), zine("b", "en", city="Leeds", country="United Kingdom", year="2004",
                                                       topics=["Poetry & Lit"], vibes=["tender"], publisher="Leeds Poets")]
    ids = lambda q: [z["id"] for z in library.search(zines, q)]
    assert ids("rosario") == ["a"]
    assert ids("Argentina 1999") == ["a"]
    assert ids("united kingdom") == ["b"]
    assert ids("spanish") == ["a"] and ids("es") == ["a"]
    assert ids("poetry tender") == ["b"]
    assert ids("leeds poets") == ["b"]
    assert ids("anarchism") == ["a", "b"]
    assert ids("2004 rosario") == []


def test_build_writes_valid_feed_and_site(project):
    put(project, zine("ok"), zine("held", flags=["content: hateful"]))
    result = site.build(load_config())
    out = project / "_site"
    catalog = json.loads((out / "data/catalog.json").read_text())
    jsonschema.validate(catalog, json.loads((REPO / "schemas/feed_catalog.json").read_text()))
    assert result["zines"] == 1 and [z["id"] for z in catalog["zines"]] == ["ok"]
    assert catalog["zines"][0]["path"] == "data/zines/ok.json"
    assert {r["code"]: r["count"] for r in catalog["languages"]}["es"] == 1
    one = json.loads((out / "data/zines/ok.json").read_text())
    jsonschema.validate(one, json.loads((REPO / "schemas/feed_zine.json").read_text()))
    assert "Translated by AI; may contain errors." in one["credit"]["text"]
    assert "same license" in one["credit"]["text"]  # share-alike
    assert one["credit"]["source_url"] == "https://archive.org/details/ok"
    assert "flags" not in one and "review" not in one and "processing" not in one
    assert not (out / "data/zines/held.json").exists()
    for f in ("index.html", "about.html", "app.js", "styles.css", "i18n.js", "theme.js", "fonts/anton-regular.woff2", "favicon.ico", "CNAME", "data/schema/feed_zine.json"):
        assert (out / f).is_file(), f


def test_site_has_no_tracking_and_credits_ia():
    html = "".join((REPO / "site" / f).read_text() for f in ("index.html", "about.html", "app.js"))
    for bad in ("google-analytics", "gtag(", "googletagmanager", "plausible", "fonts.googleapis", "<iframe"):
        assert bad not in html
    about = (REPO / "site/about.html").read_text()
    assert "Thank you to the Internet Archive" in about
    js = (REPO / "site/app.js").read_text()
    # courtesy: next spread only, lazy library covers; credit link to the Internet Archive
    assert "prefetchNext" in js and '"lazy"' in js and 't("view_ia")' in js
    # a page never dead-ends at "view it on the Internet Archive": two servers, retries, text stand-in
    assert "view_page_ia" not in js and "archiveJpg" in js and "sturdyImg" in js and "page_slow" in js


def test_preview_build_includes_held_zines_marked(project):
    put(project, zine("ok"), zine("held", flags=["content: hateful"]))
    site.build(load_config(), include_held=True)
    held = json.loads((project / "_site/data/zines/held.json").read_text())
    assert held["held"]["flags"] == ["content: hateful"]
    assert "held" not in json.loads((project / "_site/data/zines/ok.json").read_text())


def test_non_blocking_flags_publish_but_screen_flags_always_hold(project):
    config_path = project / "config.toml"
    config_path.write_text(config_path.read_text() + '\n[publish]\nnon_blocking_flags = ["content: personal info", "content: hateful"]\n')
    put(project,
        zine("contact", flags=["content: personal info - band PO box"]),
        zine("rough", flags=["content: hateful - one slur", "content: personal info - address"]),
        zine("explicit", flags=["content: personal info - address", "content: explicit - personal ads"]),
        zine("screened_out", flags=["content: hateful - slurs", "screen: hate speech - page 3"]),
        zine("unscreened", processing={}))
    assert sorted(z["id"] for z in library.published(load_config())) == ["contact", "rough"]


def test_catalog_has_cover_ratio_and_added_date(project):
    z = zine("ok")
    z["pages"][0].update(width=1000, height=1400)
    z["processing"]["processed_at"] = "2026-12-04T10:00:00+00:00"
    put(project, z)
    site.build(load_config())
    entry = json.loads((project / "_site/data/catalog.json").read_text())["zines"][0]
    assert entry["cover_ratio"] == 1.4 and entry["added"] == "2026-12-04"


def test_library_view_and_menu():
    index = (REPO / "site/index.html").read_text()
    assert 'href="#/library"' in index and 'data-nav="library"' in index
    i18n = (REPO / "site/i18n.js").read_text()
    assert i18n.count("nav_library:") == 10 and i18n.count("page_slow:") == 10
