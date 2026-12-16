"""Every test runs against a temporary config: real prompts/schemas/site, temp data folders.
No test touches the network: Internet Archive and Gemini are faked here."""

from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path

import pytest

from zines.ia import IAClient
from zines.providers import PROVIDERS

REPO = Path(__file__).resolve().parents[1]


def write_config(folder: Path, provider: str = "fake", *, cap: int = 100, max_output_tokens: int = 65536,
                 max_zines: int = 4, **retry: float) -> Path:
    retry_lines = "\n".join(f"{k} = {v}" for k, v in retry.items())
    config = folder / "config.toml"
    config.write_text(
        f"""
[ai]
provider = "{provider}"
model = "test-model"
temperature = 0.0
max_output_tokens = {max_output_tokens}

[ai.retry]
{retry_lines}

[budget]
daily_requests = {cap}
min_interval = 0

[daily]
max_zines_per_run = {max_zines}
pages_per_batch = 6
image_size = "!100,100"
max_step_failures = 3
chars_per_token = 2.5
output_fill = 0.75

[languages]
targets = ["en", "es", "pt", "fr", "de", "it", "ja", "zh", "ko", "ar"]

[catalog]
topics = ["Art & Comics", "Music & Punk", "Poetry & Lit", "Queer & Feminist", "Sci-Fi & Weird", "Politics & DIY", "Photography", "Food & Culture"]
vibes = ["gritty", "dreamy", "funny", "urgent", "nostalgic", "tender"]

[collect]
queries = ["collection:zines", "subject:fanzine"]
filter = "mediatype:texts AND licenseurl:*"
min_pages = 4
max_pages = 80
rows_per_page = 2
delay = 0
max_checks_per_run = 0
exclude_terms = ["thesis", "dissertation", "journal of", "proceedings", "annual report", "government document"]
exclude_collections = ["governmentpublications", "theses"]
institution_terms = ["university", "department", "ministry", "council"]
digitizers = ["HD LAB - CONICET"]
user_agent = "zine-library-tests/0"

[site]
url = "https://example.test/zines/"
title = "Test"

[paths]
prompts = "{REPO / 'prompts'}"
schemas = "{REPO / 'schemas'}"
fake_responses = "{REPO / 'prompts' / 'fake'}"
data = "data"
candidates = "data/catalog/candidates.jsonl"
rejected = "data/catalog/rejected.jsonl"
collect_report = "data/catalog/collect_report.json"
work = "data/work"
usage = "data/usage/requests.json"
runs = "data/usage/runs.jsonl"
library = "library/zines"
site_src = "{REPO / 'site'}"
site_out = "_site"
evals = "{REPO / 'evals' / 'examples.jsonl'}"
"""
    )
    return config


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.delenv("APP_PROVIDER", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    config = write_config(tmp_path)
    monkeypatch.setenv("APP_CONFIG", str(config))
    (tmp_path / "data").mkdir()
    return tmp_path


# --- fake Internet Archive ---------------------------------------------------------------------

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 600


def manifest(identifier: str, pages: int, with_images: bool = True) -> dict:
    items = []
    for i in range(pages):
        body = {"type": "Image", "format": "image/jpeg", "id": f"https://iiif.test/{identifier}/{i}/full/max/0/default.jpg"}
        if with_images:
            body["service"] = [{"id": f"https://iiif.test/image/{identifier}%2F{i:04d}.jp2", "type": "ImageService3"}]
        items.append({"id": f"c{i}", "type": "Canvas", "label": {"none": [str(i)]}, "width": 1000, "height": 1400,
                      "items": [{"type": "AnnotationPage", "items": [{"type": "Annotation", "motivation": "painting", "body": body}]}]})
    return {"type": "Manifest", "items": items}


class FakeIA:
    """Maps archive.org / IIIF URLs to canned responses. Records every URL requested."""

    def __init__(self, docs_by_query: dict[str, list[dict]], manifests: dict[str, dict | None],
                 broken_images: set[str] = frozenset()):
        self.docs_by_query = docs_by_query
        self.manifests = manifests
        self.broken_images = set(broken_images)
        self.urls: list[str] = []

    def __call__(self, url: str):
        self.urls.append(url)
        if url.startswith("https://archive.org/advancedsearch.php"):
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            q, rows, page = qs["q"][0], int(qs["rows"][0]), int(qs["page"][0])
            docs = next((d for k, d in self.docs_by_query.items() if f"({k})" in q), [])
            chunk = docs[(page - 1) * rows: page * rows]
            return 200, "application/json", json.dumps({"response": {"numFound": len(docs), "docs": chunk}}).encode()
        if url.startswith("https://iiif.archive.org/iiif/3/"):
            ident = urllib.parse.unquote(url.split("/iiif/3/")[1].rsplit("/manifest.json", 1)[0])
            m = self.manifests.get(ident)
            return (404, "", b"") if m is None else (200, "application/json", json.dumps(m).encode())
        if url.startswith("https://iiif.test/image/"):
            ident = urllib.parse.unquote(url.split("/image/")[1]).split("/")[0]
            if ident in self.broken_images:
                return 404, "", b""
            return 200, "image/jpeg", JPEG
        return 404, "", b""


def ia_client(fake: FakeIA) -> IAClient:
    return IAClient(fake, delay=0, sleep=lambda s: None)


def doc(identifier, title="Some Zine", license="https://creativecommons.org/publicdomain/zero/1.0/", **kw):
    d = {"identifier": identifier, "title": title, "mediatype": "texts", "licenseurl": license,
         "language": "spa", "coverage": "Argentina", "date": "1999", "subject": ["zines", "punk"],
         "collection": ["zines"], "description": "Fanzine hecho en Argentina"}
    d.update(kw)
    return {k: v for k, v in d.items() if v is not None}


def candidate(identifier: str, pages: int = 8, language: str = "es", **kw) -> dict:
    entry = {
        "id": identifier, "title": kw.pop("title", f"Zine {identifier}"), "maker": "", "publisher": "",
        "city": "", "country": "Argentina", "coverage_raw": "Argentina", "original_language": language,
        "language_raw": "spa", "year": "1999", "date_raw": "1999",
        "license": {"url": "https://creativecommons.org/publicdomain/zero/1.0/", "code": "cc0",
                    "name": "CC0 1.0 (public domain dedication)", "flags": []},
        "rights_raw": "", "source_url": f"https://archive.org/details/{identifier}",
        "manifest_url": f"https://iiif.archive.org/iiif/3/{identifier}/manifest.json",
        "page_count": pages, "subjects": ["zines"], "collections": ["zines"],
        "description_raw": "Fanzine hecho en Argentina", "flags": [], "collected_at": "2026-11-28T00:00:00+00:00",
    }
    entry.update(kw)
    return entry


def write_candidates(project: Path, entries: list[dict]) -> None:
    path = project / "data" / "catalog" / "candidates.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))


# --- fake Gemini -------------------------------------------------------------------------------

class ScriptedGemini:
    """Answers read_pages / synthesize / translate prompts like Gemini would, from the prompt text.

    Options let tests inject hallucinations, content problems, verdicts and failures."""

    def __init__(self, *, synth_origin=None, verdict="zine", content=None, page_text="Hecho en Rosario, 1999. Punk desde abajo.",
                 about="Made in Rosario in 1999 by punks, it asks readers to copy it and pass it on.", fail_prompts=()):
        self.synth_origin = synth_origin or {"publisher": "", "collective": "", "city": "Rosario", "country": "", "year": "1999"}
        self.verdict = verdict
        self.content = content or {}
        self.page_text = page_text
        self.about = about
        self.fail_prompts = set(fail_prompts)
        self.blocked_prompts: set[str] = set()  # these prompts always get a blocked reply
        self.untranslated_notes: set[str] = set()
        self.screen = {"hate": {"found": False, "reason": ""}, "right_wing": {"found": False, "reason": ""}}
        self.short_translations = 0
        self.blocked_pages: set[int] = set()  # read_pages batches containing these are "blocked"
        self.overloaded = False  # every request raises RateLimitError  # the next N translate replies stop after half the pages
        self.calls: list[tuple[str, int]] = []  # (prompt_name, n_images)
        self.prompts: list[str] = []

    def __call__(self, prompt, *, config, prompt_name, schema=None, images=None):
        self.calls.append((prompt_name, len(images or [])))
        self.prompts.append(prompt)
        if prompt_name in self.fail_prompts:
            return "not json at all"
        if prompt_name in self.blocked_prompts:
            raise ValueError("Gemini blocked the reply (block_reason=BlockedReason.PROHIBITED_CONTENT, finish_reason=None)")
        if self.overloaded:
            from zines.providers import RateLimitError
            raise RateLimitError("503 UNAVAILABLE: high demand")
        if prompt_name == "read_pages":
            nums = [int(n) for n in re.search(r"They are pages ([\d, ]+)\s+of", prompt).group(1).split(",")]
            if self.blocked_pages & set(nums):
                raise ValueError("Gemini blocked the reply (block_reason=None, finish_reason=RECITATION)")
            return json.dumps({
                "pages": [{"page": n, "text": f"p{n}: {self.page_text}"} for n in nums],
                "language": "es", "is_zine": {"verdict": self.verdict, "reason": "test"},
                "topics": ["Music & Punk", "Not A Real Topic"], "vibes": ["gritty", "urgent", "sparkly"],
                "origin": {"publisher": "", "collective": "", "city": "Rosario", "country": "", "year": "1999", "evidence": ["p1"]},
                "facts": ["page 1: made in Rosario in 1999"],
                "content": {"explicit": False, "hateful": False, "personal_info": False, "notes": "", **self.content},
            })
        if prompt_name == "synthesize":
            return json.dumps({
                "is_zine": {"verdict": self.verdict, "reason": "test reason"},
                "topics": ["Music & Punk", "Bogus"], "vibes": ["gritty", "urgent", "nostalgic", "dreamy"],
                "origin": {**self.synth_origin, "evidence": ["page 1"]},
                "original_language": "es",
                "description_en": "A punk fanzine from Rosario.", "about_en": self.about,
                "description_original": "Un fanzine punk de Rosario.", "about_original": "Hecho en Rosario en 1999.",
            })
        if prompt_name == "screen":
            return json.dumps(self.screen)
        if prompt_name == "translate":
            langs = json.loads(prompt.split("Languages (code and name): ", 1)[1].split("\n", 1)[0])
            pages_json = prompt.split("Pages (JSON):\n", 1)[1].split("\n\nReturn JSON", 1)[0]
            pages = json.loads(pages_json)
            out = []
            for i, l in enumerate(langs):
                these = pages
                if self.short_translations and len(pages) > 1 and i == 0:
                    self.short_translations -= 1
                    these = pages[: len(pages) // 2]
                out.append({"language": l["code"], "pages": [{"page": p["page"], "text": f"[{l['name']}] {p['text'][:20]}"} for p in these]})
            return json.dumps({"translations": out})
        if prompt_name == "translate_notes":
            langs = json.loads(prompt.split("Languages (code and name): ", 1)[1].split("\n", 1)[0])
            script = {"ja": ("日本語の説明", "日本語の紹介"), "zh": ("中文说明", "中文介绍"),
                      "ko": ("한국어 설명", "한국어 소개"), "ar": ("وصف عربي", "نبذة عربية")}
            notes = []
            for l in langs:
                if l["code"] in self.untranslated_notes:
                    notes.append({"language": l["code"], "description": "A punk fanzine from Rosario.", "about": self.about})
                else:
                    tag = f"[{l['name']}]"
                    desc, about = script.get(l["code"], (f"{tag} description", f"{tag} about"))
                    notes.append({"language": l["code"], "description": desc, "about": about})
            return json.dumps({"notes": notes})
        raise AssertionError(prompt_name)


@pytest.fixture
def gemini(project, monkeypatch):
    fake = ScriptedGemini()
    monkeypatch.setitem(PROVIDERS, "scripted", fake)
    monkeypatch.setenv("APP_PROVIDER", "scripted")
    return fake
