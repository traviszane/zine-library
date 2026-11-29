from zines import weekly


def zine(**kw):
    z = {"id": "z1", "title": "Bash The Fash 1", "publisher": "Ediciones Mugre", "collective": "Crew X",
         "city": "Rosario", "country": "Argentina", "year": "1999", "page_count": 16, "original_language": "es",
         "license": {"name": "CC0 1.0 (public domain dedication)", "url": "https://creativecommons.org/publicdomain/zero/1.0/"},
         "source_url": "https://archive.org/details/z1", "about": {"en": "Made in Rosario in 1999."},
         "topics": ["Music & Punk"], "vibes": ["gritty"], "flags": [], "review": {"approved": True},
         "processing": {"ungrounded_dropped": ["city='Berlin'"]}}
    z.update(kw)
    return z


def test_summary_lists_every_field_and_flags():
    held = zine(id="z2", title="Held | Zine", flags=["content: personal info - page 2 phone"], review={"approved": False})
    body = weekly.render([zine(), held], rejected=[{"id": "r1", "title": "Annual Report", "reason": "institutional"}],
                         usage={"2026-11-29": 13})
    assert "**1 ready to publish**, **1 held for review**, 1 rejected" in body
    for text in ("Bash The Fash 1", "Ediciones Mugre / Crew X", "Rosario, Argentina", "1999",
                 "[CC0 1.0 (public domain dedication)](https://creativecommons.org/publicdomain/zero/1.0/)",
                 "| 16 |", "> Made in Rosario in 1999.", "Music & Punk", "gritty",
                 "**Flags:** none", "content: personal info - page 2 phone", "Held \\| Zine",
                 "Annual Report", "Gemini requests used this week: 13", "Blanked (not found", "city='Berlin'"):
        assert text in body, text
    assert body.index("Ready to publish") < body.index("Held for review")


def test_summary_unknown_fields_show_dash():
    body = weekly.render([zine(publisher="", collective="", maker="", city="", country="", year="")])
    assert "| — | — | — |" in body
