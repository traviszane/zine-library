"""Daily job: read and translate up to 4 zines from the catalog with Gemini, under a daily cap.

Run: zines daily   (or: make daily). GitHub Actions runs it on the `review` branch.

Per zine (state in data/work/<id>.json, so unfinished work resumes on the next run):
  1. reading     - page images in batches of up to 6 -> page text, zine check, topics, vibes,
                   origin, facts, content flags  (prompt: read_pages)
  2. synthesis   - About note, one-line description, final origin  (prompt: synthesize)
                   then the grounding rule: origin values not found in the metadata or the
                   page text are blanked.
  3. translation - one request per target language, split into parts only when the
                   estimated output exceeds the model's output limit  (prompt: translate)
Finished zines are written to library/zines/<id>.json. Flagged zines are held there with
`review.approved = false` and never published until a human approves them.
"""

from __future__ import annotations

import json
import random
import re
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path

from . import geo, licenses
from .ai import ask
from .budget import Budget, CapReached, Ledger
from .collect import append_jsonl, read_jsonl
from .config import Config, load_config
from .ia import IAClient, manifest_pages
from .providers import RateLimitError

ORIGIN_FIELDS = ("publisher", "collective", "city", "country", "year")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --- grounding ---------------------------------------------------------------------------------

def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()


def source_text(entry: dict, page_texts: list[str]) -> str:
    meta = [entry.get(k, "") for k in ("title", "maker", "publisher", "city", "country", "coverage_raw",
                                         "year", "date_raw", "description_raw")]
    meta += entry.get("subjects", [])
    return _norm(" \n ".join([*map(str, meta), *page_texts]))


def ground_origin(origin: dict, sources: str) -> tuple[dict, list[str]]:
    """Keep an origin value only if it appears in the sources. Returns (origin, dropped)."""
    kept, dropped = {}, []
    padded = f" {sources} "
    for field in ORIGIN_FIELDS:
        value = (origin.get(field) or "").strip()
        if value and _norm(value) and f" {_norm(value)} " in padded:
            kept[field] = value
        else:
            kept[field] = ""
            if value:
                dropped.append(f"{field}={value!r}")
    return kept, dropped


def ungrounded_years(text: str, sources: str) -> list[str]:
    return [y for y in re.findall(r"\b(1[89]\d\d|20\d\d)\b", text or "") if y not in sources]


NON_LATIN = {"ja", "zh", "ko", "ar"}


def translated(text: str, english: str, lang: str) -> bool:
    """A translation must exist, differ from the English source and, for non-Latin scripts,
    be mostly written in that script."""
    text = (text or "").strip()
    if not text or text == english.strip():
        return False
    if lang in NON_LATIN:
        # Count native-script characters against ASCII *words*, so a note full of English names
        # and titles (one Chinese character vs. a whole Latin word) still counts as translated.
        native = sum(1 for c in text if c.isalpha() and not c.isascii())
        latin_words = len(re.findall(r"[A-Za-z]+", text))
        if native < 4 or native < latin_words:
            return False
    return True


# --- helpers -----------------------------------------------------------------------------------

def _pick(values: list[str], allowed: list[str], limit: int) -> list[str]:
    lookup = {a.lower(): a for a in allowed}
    out = []
    for v in values:
        a = lookup.get(str(v).strip().lower())
        if a and a not in out:
            out.append(a)
    return out[:limit]


def _map_pages(requested: list[int], returned: list[dict]) -> dict[int, str]:
    """Match returned page texts to requested page numbers (by number, else by position)."""
    by_num = {int(p["page"]): p["text"] for p in returned if isinstance(p.get("page"), int)}
    if set(requested) <= set(by_num):
        return {n: by_num[n] for n in requested}
    if len(returned) == len(requested):
        return {n: p["text"] for n, p in zip(requested, returned)}
    raise ValueError(f"model returned pages {sorted(by_num)} for requested {requested}")


def _returned_pages(requested: list[int], returned: list[dict]) -> dict[int, str]:
    """The requested pages the model did return, by page number (for partial replies)."""
    want = set(requested)
    return {int(p["page"]): p["text"] for p in returned
            if isinstance(p.get("page"), int) and int(p["page"]) in want and str(p.get("text", "")).strip()}


def screen_failures(result: dict) -> list[str]:
    """Reasons a zine is kept out by the owner's screen (hate speech, right-wing politics)."""
    labels = {"hate": "hate speech", "right_wing": "right-wing politics"}
    return [f"screen: {labels[k]} - {result[k].get('reason', '')}".strip(" -")
            for k in labels if result.get(k, {}).get("found")]


def skipped_batch(nums: list[int], reason: str) -> dict:
    """Stand-in for a page batch Gemini would not transcribe: no text, no opinions."""
    return {"texts": {str(n): "" for n in nums}, "skipped": reason[-200:], "language": "",
            "is_zine": {"verdict": "unsure", "reason": "pages not transcribed"}, "topics": [], "vibes": [],
            "origin": {"publisher": "", "collective": "", "city": "", "country": "", "year": "", "evidence": []},
            "facts": [], "content": {"explicit": False, "hateful": False, "personal_info": False, "notes": ""}}


def _normalize_translation(tr: dict) -> dict:
    """Translation state is {"texts": {page: text}}. Older state kept {"parts", "done"}."""
    texts = tr.setdefault("texts", {})
    for part in (tr.pop("done", None) or {}).values():
        texts.update(part.get("texts", {}))
    tr.pop("parts", None)
    return tr


def plan_parts(pages: list[dict], config: Config, languages: int = 1) -> list[list[int]]:
    """Split pages so each part's estimated output (for `languages` translations at once) fits
    the model's output limit."""
    d = config.section("daily")
    budget_tokens = config.max_output_tokens * float(d.get("output_fill", 0.75)) / max(1, languages)
    cpt = float(d.get("chars_per_token", 2.5))
    parts, current, size = [], [], 0.0
    for p in pages:
        cost = (len(p["text"]) + 40) / cpt
        if current and size + cost > budget_tokens:
            parts.append(current)
            current, size = [], 0.0
        current.append(p["page"])
        size += cost
    if current or not parts:
        parts.append(current)
    return parts


class Job:
    def __init__(self, config: Config, budget: Budget, ia: IAClient, log=print):
        self.config, self.budget, self.ia, self.log = config, budget, ia, log
        self.d = config.section("daily")
        self.cat = config.section("catalog")
        self.targets = config.section("languages")["targets"]
        self.work_dir = config.path("work")
        self.library = config.path("library")
        self.overloaded = 0  # Gemini "overloaded" errors this run

    # state
    def work_path(self, zid: str) -> Path:
        return self.work_dir / f"{zid}.json"

    def load(self, zid: str) -> dict | None:
        p = self.work_path(zid)
        return json.loads(p.read_text()) if p.is_file() else None

    def save(self, w: dict) -> None:
        w["updated_at"] = _now()
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.work_path(w["id"]).write_text(json.dumps(w, indent=1, ensure_ascii=False) + "\n")

    def call(self, w: dict, step: str, prompt: str, inputs: dict, schema: str, images=None) -> dict | None:
        """One AI step with error accounting. Returns None on a (non-cap) failure.

        A blocked reply (e.g. a RECITATION block) is retried once right away, not on the next
        nightly run: blocks are usually repeatable, and waiting a day per attempt let zines with a
        few refused pages sit "in progress" for over a week (which trips the health check)."""
        result = self._call_once(w, step, prompt, inputs, schema, images)
        errs = w.get("errors", {}).get(step, [])
        if result is None and w["status"] != "failed" and errs and "blocked the reply" in errs[-1]:
            self.log(f"  {w['id']} {step}: blocked, retrying once now")
            result = self._call_once(w, step, prompt, inputs, schema, images)
            blocks = [e for e in w.get("errors", {}).get(step, []) if "blocked the reply" in e]
            if result is None and len(blocks) >= 2 and not step.startswith("read:"):
                w["status"] = "failed"  # refused twice: this step won't work (read steps skip pages instead)
                self.save(w)
        return result

    def _call_once(self, w: dict, step: str, prompt: str, inputs: dict, schema: str, images=None) -> dict | None:
        before = self.budget.used
        try:
            result = ask(prompt, inputs, schema, images=images, budget=self.budget)
        except CapReached:
            w["requests_used"] = w.get("requests_used", 0) + (self.budget.used - before)
            self.save(w)
            raise
        except RateLimitError as exc:  # Gemini overloaded even after retries: not the zine's fault
            w["requests_used"] = w.get("requests_used", 0) + (self.budget.used - before)
            w.setdefault("transient_errors", []).append(f"{_now()} {step}: {str(exc)[:200]}")
            self.overloaded += 1
            self.save(w)
            self.log(f"  {w['id']} {step}: Gemini overloaded, will retry next run")
            return None
        except Exception as exc:  # invalid JSON, schema mismatch, blocked reply, API error
            w["requests_used"] = w.get("requests_used", 0) + (self.budget.used - before)
            errs = w.setdefault("errors", {})
            errs.setdefault(step, []).append(f"{_now()} {type(exc).__name__}: {str(exc)[:300]}")
            if len(errs[step]) >= int(self.d.get("max_step_failures", 3)):
                w["status"] = "failed"
            self.save(w)
            self.log(f"  {w['id']} {step}: {type(exc).__name__}: {str(exc)[:200]}")
            return None
        w["requests_used"] = w.get("requests_used", 0) + (self.budget.used - before)
        return result

    # steps
    def normalize(self, entry: dict) -> dict:
        """Move digitizing labs out of `publisher` (also for entries collected before the rule)."""
        from .collect import split_digitizers

        pubs, dig = split_digitizers([p.strip() for p in entry.get("publisher", "").split(";") if p.strip()],
                                     self.config.section("collect").get("digitizers", []))
        if dig:
            entry = {**entry, "publisher": "; ".join(pubs),
                     "digitized_by": "; ".join(filter(None, [entry.get("digitized_by", ""), *dig]))}
        return entry

    def start(self, entry: dict) -> dict:
        entry = self.normalize(entry)
        w = {"id": entry["id"], "status": "reading", "started_at": _now(), "entry": entry,
             "pages": [], "batches": {}, "synthesis": None, "translations": {}, "requests_used": 0}
        self.save(w)
        return w

    def process(self, w: dict) -> str:
        w["entry"] = entry = self.normalize(w["entry"])
        if not w["pages"]:
            w["pages"] = manifest_pages(self.ia.manifest(w["id"]))
            self.save(w)
        pages = w["pages"]
        size = int(self.d.get("pages_per_batch", 6))
        meta = {k: entry.get(k) for k in ("title", "maker", "publisher", "city", "country", "coverage_raw",
                                          "language_raw", "year", "date_raw", "subjects", "description_raw")}

        # 1. reading
        for start in range(0, len(pages), size):
            key = str(start // size)
            if key in w["batches"]:
                continue
            chunk = pages[start:start + size]
            images = [self.ia.image(p["image"], self.image_size(p)) for p in chunk]
            nums = [p["n"] for p in chunk]
            result = self.call(w, f"read:{key}", "read_pages", {
                "page_count": len(chunk), "page_numbers": ", ".join(map(str, nums)), "total_pages": len(pages),
                "metadata": meta, "topics": self.cat["topics"], "vibes": self.cat["vibes"],
            }, "page_batch", images=images)
            if result is None:
                blocks = [e for e in w.get("errors", {}).get(f"read:{key}", []) if "blocked the reply" in e]
                if len(blocks) < 2:
                    return w["status"]
                # Gemini refuses to transcribe these pages (e.g. a "recitation" block). Keep the
                # zine: these pages show their scan with no text, the rest reads normally.
                w["status"] = "reading"
                w["batches"][key] = skipped_batch(nums, blocks[-1])
                n_skipped = sum(1 for b in w["batches"].values() if b.get("skipped"))
                if n_skipped * 2 > -(-len(pages) // size):
                    w["status"] = "failed"
                    self.save(w)
                    return "failed"
                self.save(w)
                continue
            try:
                result["texts"] = {str(n): t for n, t in _map_pages(nums, result.pop("pages")).items()}
            except ValueError as exc:
                w.setdefault("errors", {}).setdefault(f"read:{key}", []).append(str(exc))
                self.save(w)
                return w["status"]
            w["batches"][key] = result
            self.save(w)

        texts = self.page_texts(w)
        sources = source_text(entry, texts)

        # 2. synthesis + grounding
        if w["synthesis"] is None:
            batches = [{k: b[k] for k in ("language", "is_zine", "topics", "vibes", "origin", "facts", "content")}
                       for _, b in sorted(w["batches"].items(), key=lambda kv: int(kv[0])) if not b.get("skipped")]
            joined = "\n\n".join(f"[page {i}]\n{t}" for i, t in enumerate(texts, 1))[:40000]
            hint = entry.get("original_language") or batches[0]["language"] if batches else ""
            result = self.call(w, "synthesize", "synthesize", {
                "metadata": meta, "batches": batches, "text": joined,
                "topics": self.cat["topics"], "vibes": self.cat["vibes"],
                "original_language_hint": geo.language_name(hint) if hint else "unknown",
            }, "synthesis")
            if result is None:
                return w["status"]
            origin, dropped = ground_origin(result["origin"], sources)
            result["origin"] = origin
            result["ungrounded_dropped"] = dropped
            result["topics"] = _pick(result["topics"], self.cat["topics"], 2)
            result["vibes"] = _pick(result["vibes"], self.cat["vibes"], 3)
            w["synthesis"] = result
            w["flags"] = self.flags(w, sources)
            if result["is_zine"]["verdict"] == "not_zine":
                w["status"] = "rejected"
                self.save(w)
                return "rejected"
            w["status"] = "translating"
            self.save(w)

        syn = w["synthesis"]

        # 2b. the owner's screen: no hate speech, no right-wing politics. Runs before translation
        # so excluded zines cost no translation requests.
        if "screen" not in w:
            result = self.screen(w, entry, syn["about_en"], "\n\n".join(
                f"[page {i}]\n{t}" for i, t in enumerate(texts, 1)))
            if result is None:
                return w["status"]
            w["screen"] = result
            if screen_failures(result):
                w["status"] = "excluded"
                self.save(w)
                return "excluded"
            self.save(w)

        # 3a. description + About note into every non-English target, in one small request
        notes = w.setdefault("notes", {})
        missing = [l for l in self.targets if l != "en" and l not in notes]
        if missing:
            result = self.call(w, "notes", "translate_notes", {
                "description": syn["description_en"], "about": syn["about_en"],
                "languages": [{"code": l, "name": geo.language_name(l)} for l in missing],
            }, "notes")
            if result is None:
                return w["status"]
            for n in result["notes"]:
                lang = geo.language_code(n.get("language", "")) or n.get("language", "")
                if lang in missing and translated(n["about"], syn["about_en"], lang) \
                        and translated(n["description"], syn["description_en"], lang):
                    notes[lang] = {"description": n["description"].strip(), "about": n["about"].strip()}
            still = [l for l in missing if l not in notes]
            if still:
                w.setdefault("errors", {}).setdefault("notes", []).append(f"{_now()} untranslated notes for {still}")
                if len(w["errors"]["notes"]) >= int(self.d.get("max_step_failures", 3)):
                    w["status"] = "failed"
                self.save(w)
                return w["status"]
            self.save(w)

        # 3b. page translation: several languages per request ([daily].languages_per_request).
        # Partial replies are kept; the next request asks only for what is still missing.
        orig = self.original_language(w)
        page_list = [{"page": i, "text": t} for i, t in enumerate(texts, 1)]
        blank = {p["page"] for p in page_list if not p["text"].strip()}
        # A zine whose batched request failed falls back to one language per request.
        per_request = max(1, int(w.get("languages_per_request") or self.d.get("languages_per_request", 3)))
        langs = [l for l in self.targets if l != orig]
        for lang in langs:
            _normalize_translation(w["translations"].setdefault(lang, {}))

        def missing(lang: str) -> list[int]:
            got = w["translations"][lang]["texts"]
            return [p["page"] for p in page_list if p["page"] not in blank and str(p["page"]) not in got]

        while todo := [l for l in langs if missing(l)]:
            group = todo[:per_request]
            wanted = sorted(set().union(*(missing(l) for l in group)))
            part = plan_parts([p for p in page_list if p["page"] in wanted], self.config, len(group))[0]
            step = f"translate:{group[0]}"
            result = self.call(w, step, "translate", {
                "source_language": geo.language_name(orig) if orig else "the original language",
                "languages": [{"code": l, "name": geo.language_name(l)} for l in group],
                "title": w["entry"]["title"],
                "pages": [p for p in page_list if p["page"] in part],
            }, "translation")
            if result is None:
                if per_request > 1:
                    w["languages_per_request"] = 1
                    self.save(w)
                return w["status"]
            progress = 0
            for item in result.get("translations", []):
                lang = geo.language_code(item.get("language", "")) or item.get("language", "")
                if lang not in group:
                    continue
                got = w["translations"][lang]["texts"]
                for n, text in _returned_pages(part, item.get("pages", [])).items():
                    if str(n) not in got:
                        got[str(n)] = text
                        progress += 1
            if not progress:
                errs = w.setdefault("errors", {}).setdefault(step, [])
                errs.append(f"{_now()} no usable pages for {group}")
                if len(errs) >= int(self.d.get("max_step_failures", 3)):
                    w["status"] = "failed"
                if per_request > 1:
                    w["languages_per_request"] = 1
                self.save(w)
                return w["status"]
            asked = len(group) * len(part)
            if progress < asked:
                self.log(f"  {w['id']} {step}: got {progress}/{asked} page translations, rest queued")
            self.save(w)

        self.finish(w)
        return "done"

    def page_texts(self, w: dict) -> list[str]:
        merged: dict[int, str] = {}
        for b in w["batches"].values():
            merged.update({int(k): v for k, v in b["texts"].items()})
        return [merged.get(p["n"], "") for p in w["pages"]]

    def original_language(self, w: dict) -> str:
        meta = w["entry"].get("original_language", "")
        model = geo.language_code((w.get("synthesis") or {}).get("original_language", ""))
        return meta or model

    def image_size(self, page: dict) -> str:
        """IIIF size for reading: the configured box, or "max" when the scan already fits inside it
        (IIIF answers HTTP 400 rather than upscale)."""
        size = self.d.get("image_size", "!1400,1400")
        box = [int(n) for n in re.findall(r"\d+", size)]
        w, h = page.get("width") or 0, page.get("height") or 0
        if len(box) == 2 and w and h and w <= box[0] and h <= box[1]:
            return "max"
        return size

    def screen(self, w: dict, entry: dict, about: str, text: str) -> dict | None:
        meta = {k: entry.get(k) for k in ("title", "maker", "publisher", "subjects", "description_raw")}
        return self.call(w, "screen", "screen", {
            "title": entry.get("title", ""), "about": about, "metadata": meta, "text": text[:40000],
        }, "screen")

    def screen_library(self) -> list[dict]:
        """Screen finished zines that predate the screen. Failures are hidden (approved: false)."""
        done = []
        if not self.library.is_dir():
            return done
        for path in sorted(self.library.glob("*.json")):
            z = json.loads(path.read_text())
            if "screen" in z.get("processing", {}):
                continue
            pages = z["text"].get(z.get("original_language") or "und") or next(iter(z["text"].values()), [])
            text = "\n\n".join(f"[page {i}]\n{t}" for i, t in enumerate(pages, 1))
            entry = {"title": z["title"], "maker": z.get("maker"), "publisher": z.get("publisher"),
                     "subjects": z.get("subjects", []), "description_raw": z["description"].get("en", "")}
            before = self.budget.used
            try:
                result = ask("screen", {"title": z["title"], "about": z["about"].get("en", ""),
                                        "metadata": entry, "text": text[:40000]}, "screen", budget=self.budget)
            except CapReached:
                raise
            except Exception as exc:
                self.log(f"  {z['id']} screen: {type(exc).__name__}: {str(exc)[:200]}")
                continue
            failures = screen_failures(result)
            z["processing"]["screen"] = result
            z["processing"]["requests_used"] = z["processing"].get("requests_used", 0) + self.budget.used - before
            if failures:
                z["flags"] = list(dict.fromkeys(z.get("flags", []) + failures))
                z["review"] = {"approved": False, "notes": "kept out by the screen"}
            path.write_text(json.dumps(z, indent=1, ensure_ascii=False) + "\n")
            self.log(f"screened {z['id']}: {'; '.join(failures) or 'ok'}")
            done.append({"id": z["id"], "title": z["title"], "status": "excluded" if failures else "screened"})
        return done

    def flags(self, w: dict, sources: str) -> list[str]:
        flags = list(w["entry"].get("flags", []))
        lic = licenses.classify(w["entry"]["license"]["url"])
        if not lic.accepted:  # defensive: catalog entries are pre-filtered
            flags.append(f"license: {lic.reason}")
        for b in w["batches"].values():
            c = b["content"]
            for kind in ("explicit", "hateful", "personal_info"):
                if c.get(kind):
                    flags.append(f"content: {kind.replace('_', ' ')} - {c.get('notes', '')}".strip(" -"))
        syn = w["synthesis"]
        verdict = syn["is_zine"]["verdict"]
        if verdict != "zine":
            flags.append(f"zine check: {verdict} - {syn['is_zine']['reason']}")
        verdicts = {b["is_zine"]["verdict"] for b in w["batches"].values()}
        if "not_zine" in verdicts and verdict == "zine":
            flags.append("zine check: some page batches said not_zine")
        years = ungrounded_years(syn["about_en"], sources)
        if years:
            flags.append(f"about note: years not found in sources {years}")
        for item in syn.get("ungrounded_dropped", []):
            value = item.split("=", 1)[1].strip("'\"")
            if value and _norm(value) in _norm(syn["about_en"]):
                flags.append(f"about note mentions ungrounded {item}")
        return list(dict.fromkeys(flags))

    def finish(self, w: dict) -> None:
        entry, syn = w["entry"], w["synthesis"]
        orig = self.original_language(w)
        texts = self.page_texts(w)
        text = {orig or "und": texts}
        description = {"en": syn["description_en"]}
        about = {"en": syn["about_en"]}
        for lang, note in w.get("notes", {}).items():
            description[lang] = note["description"]
            about[lang] = note["about"]
        if orig and orig != "en" and orig in self.targets and orig not in about and syn.get("about_original"):
            description[orig] = syn.get("description_original") or ""
            about[orig] = syn["about_original"]
        for lang, tr in w["translations"].items():
            got = _normalize_translation(tr)["texts"]
            text[lang] = [got.get(str(i), "") for i in range(1, len(texts) + 1)]
        origin = dict(syn["origin"])
        digitizers = {d.lower() for d in self.config.section("collect").get("digitizers", [])}
        if origin["publisher"].strip().lower() in digitizers:
            origin["publisher"] = ""
        lic = entry["license"]
        record = {
            "id": entry["id"],
            "title": entry["title"],
            "maker": entry.get("maker", ""),
            "publisher": origin["publisher"] or entry.get("publisher", ""),
            "collective": origin["collective"],
            "digitized_by": entry.get("digitized_by", ""),
            "city": origin["city"] or entry.get("city", ""),
            "country": origin["country"] or entry.get("country", ""),
            "year": origin["year"] or entry.get("year", ""),
            "original_language": orig,
            "languages": sorted(set(text) & set(self.targets)),
            "topics": syn["topics"],
            "vibes": syn["vibes"],
            "description": description,
            "about": about,
            "license": {"code": lic["code"], "name": lic["name"], "url": lic["url"],
                        "share_alike": licenses.share_alike(lic["code"])},
            "source_url": entry["source_url"],
            "manifest_url": entry["manifest_url"],
            "page_count": len(w["pages"]),
            "subjects": entry.get("subjects", []),
            "pages": w["pages"],
            "text": text,
            "flags": w.get("flags", []),
            "review": {"approved": not w.get("flags"), "notes": ""},
            "processing": {"model": self.config.model, "requests_used": w.get("requests_used", 0),
                           "processed_at": _now(), "zine_check": syn["is_zine"],
                           "ungrounded_dropped": syn.get("ungrounded_dropped", []),
                           "screen": w.get("screen")},
        }
        self.library.mkdir(parents=True, exist_ok=True)
        (self.library / f"{entry['id']}.json").write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n")
        w["status"] = "done"
        self.save(w)


def _days_since(value: str) -> float:
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return 0.0
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - d).total_seconds() / 86400


def run(today: date | None = None, ia: IAClient | None = None, config: Config | None = None, log=print) -> dict:
    config = config or load_config()
    today = today or datetime.now(timezone.utc).date()
    day = today.isoformat()
    report = {"date": day, "provider": config.provider, "started_at": _now(), "zines": []}
    if config.provider == "fake":
        report["note"] = "fake provider: dry run, nothing processed (set APP_PROVIDER=gemini)"
        log(report["note"])
        return report

    b = config.section("budget")
    ledger = Ledger(config.path("usage"))
    budget = Budget(int(b.get("daily_requests", 100)), ledger.used(day), float(b.get("min_interval", 0)))
    job = Job(config, budget, ia or IAClient.from_config(config), log)
    limit = int(job.d.get("max_zines_per_run", 4))
    give_up = int(job.d.get("give_up_after_days", 5))

    in_progress = []
    if job.work_dir.is_dir():
        for p in sorted(job.work_dir.glob("*.json")):
            w = json.loads(p.read_text())
            if w["status"] in ("reading", "translating"):
                if _days_since(w.get("started_at", "")) > give_up:
                    # Self-healing: a zine Gemini keeps refusing or failing on is set aside, so the
                    # queue keeps moving and the health check never has a stuck zine to report.
                    w["status"] = "failed"
                    w["gave_up"] = f"still in progress after {give_up} days"
                    job.save(w)
                    log(f"  {w['id']}: gave up after {give_up} days in progress")
                    continue
                in_progress.append(w)
    started = {p.stem for p in job.work_dir.glob("*.json")} if job.work_dir.is_dir() else set()
    fresh = [c for c in read_jsonl(config.path("candidates")) if c["id"] not in started]
    random.Random(day).shuffle(fresh)

    queue = in_progress[:limit]
    while len(queue) < limit and fresh:
        queue.append(fresh.pop())
    try:
        report["screened"] = job.screen_library()
        for item in queue:
            if budget.remaining == 0:
                break
            if job.overloaded >= 2:  # Gemini is having a bad day: keep the allowance for the next run
                report["stopped"] = "Gemini overloaded"
                log("stopped: Gemini overloaded; unfinished work is queued for the next run")
                break
            w = item if "status" in item and "entry" in item else job.start(item)
            log(f"processing {w['id']} ({w['status']})")
            try:
                status = job.process(w)
            except CapReached:
                raise
            except Exception as exc:  # e.g. the Internet Archive is briefly down: pause this zine only
                fetch = w.setdefault("errors", {}).setdefault("fetch", [])
                fetch.append(f"{_now()} {type(exc).__name__}: {str(exc)[:300]}")
                if len(fetch) >= int(job.d.get("max_fetch_failures", 5)):
                    w["status"] = "failed"  # stop taking a slot in every run
                job.save(w)
                log(f"  {w['id']}: paused, {type(exc).__name__}: {str(exc)[:200]}")
                status = w["status"]
            report["zines"].append({"id": w["id"], "title": w["entry"]["title"], "status": status,
                                    "requests_used": w.get("requests_used", 0)})
    except CapReached as exc:
        report["stopped"] = str(exc)
        log(f"stopped: {exc}; unfinished work is queued for the next run")
    finally:
        ledger.record(day, budget.used)
    report["requests_this_run"] = budget.used_this_run
    report["requests_today"] = budget.used
    report["cap"] = budget.cap
    report["queued"] = sorted(p.stem for p in job.work_dir.glob("*.json")
                              if json.loads(p.read_text())["status"] in ("reading", "translating")) if job.work_dir.is_dir() else []
    report["finished_at"] = _now()
    append_jsonl(config.path("runs"), report)
    log(f"Gemini requests this run: {budget.used_this_run} (today {budget.used}/{budget.cap})")
    return report


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, ensure_ascii=False))
