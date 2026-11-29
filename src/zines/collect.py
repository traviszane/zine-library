"""Collector: find independent zines on the Internet Archive and catalog them (metadata only).

Run: zines collect   (or: make collect)

Pipeline per search result: skip known ids -> license rule -> non-zine filter ->
IIIF manifest -> page count (4-80) -> first page image loads -> catalog entry.
Accepted entries go to data/catalog/candidates.jsonl, rejections (with reasons) to
data/catalog/rejected.jsonl, so later runs only look at new items. No scans are stored.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import geo, licenses
from .config import Config, load_config
from .ia import DETAILS_URL, MANIFEST_URL, HTTPStatusError, IAClient, manifest_pages


def _as_list(v) -> list[str]:
    if v is None:
        return []
    return [str(x) for x in v] if isinstance(v, list) else [str(v)]


def _first(v) -> str:
    items = _as_list(v)
    return items[0].strip() if items else ""


def _terms_regex(terms: list[str]) -> re.Pattern | None:
    if not terms:
        return None
    return re.compile(r"(?<![\w])(?:" + "|".join(re.escape(t) for t in terms) + r")(?![\w])", re.I)


def non_zine_reason(doc: dict, rules: dict) -> str:
    """Return why a search result is not an independent zine, or '' if it may be one."""
    exclude = _terms_regex(rules.get("exclude_terms", []))
    institution = _terms_regex(rules.get("institution_terms", []))
    title = _first(doc.get("title"))
    subjects = _as_list(doc.get("subject"))
    makers = _as_list(doc.get("creator")) + _as_list(doc.get("publisher"))
    collections = [c.lower() for c in _as_list(doc.get("collection"))]

    for c in collections:
        if c in {x.lower() for x in rules.get("exclude_collections", [])}:
            return f"excluded collection '{c}'"
    haystack = " | ".join([title, *subjects, *makers])
    if exclude and (m := exclude.search(haystack)):
        return f"non-zine term '{m.group(0)}'"
    if re.search(r"\bnewsletter\b", title + " " + " ".join(subjects), re.I) and institution:
        if m := institution.search(" | ".join(makers + [title])):
            return f"institutional newsletter ('{m.group(0)}')"
    return ""


def year_of(doc: dict) -> str:
    for key in ("year", "date"):
        if m := re.search(r"\b(1[89]\d\d|20\d\d)\b", _first(doc.get(key))):
            return m.group(1)
    return ""


def split_digitizers(publishers: list[str], digitizers: list[str]) -> tuple[list[str], list[str]]:
    known = {d.strip().lower() for d in digitizers}
    pubs = [p for p in publishers if p.strip().lower() not in known]
    return pubs, [p for p in publishers if p.strip().lower() in known]


def catalog_entry(doc: dict, lic: licenses.License, pages: list[dict], digitizers: list[str] = ()) -> dict:
    ident = doc["identifier"]
    publishers, digitized_by = split_digitizers(_as_list(doc.get("publisher")), list(digitizers))
    city, country = geo.parse_coverage(doc.get("coverage"))
    flags = [f"license: {f}" for f in lic.flags]
    return {
        "id": ident,
        "title": _first(doc.get("title")),
        "maker": "; ".join(_as_list(doc.get("creator"))),
        "publisher": "; ".join(publishers),
        "digitized_by": "; ".join(digitized_by),
        "city": city,
        "country": country,
        "coverage_raw": "; ".join(_as_list(doc.get("coverage"))),
        "original_language": geo.language_code(doc.get("language")),
        "language_raw": "; ".join(_as_list(doc.get("language"))),
        "year": year_of(doc),
        "date_raw": _first(doc.get("date")),
        "license": lic.as_dict(),
        "rights_raw": "; ".join(_as_list(doc.get("rights"))),
        "source_url": DETAILS_URL.format(id=ident),
        "manifest_url": MANIFEST_URL.format(id=ident),
        "page_count": len(pages),
        "subjects": _as_list(doc.get("subject")),
        "collections": _as_list(doc.get("collection")),
        "description_raw": "\n".join(_as_list(doc.get("description"))),
        "flags": flags,
        "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def run(client: IAClient | None = None, config: Config | None = None, log=print) -> dict:
    config = config or load_config()
    rules = config.section("collect")
    client = client or IAClient.from_config(config)
    cand_path, rej_path = config.path("candidates"), config.path("rejected")
    known = {r["id"] for r in read_jsonl(cand_path)} | {r["id"] for r in read_jsonl(rej_path)}
    min_p, max_p = int(rules.get("min_pages", 4)), int(rules.get("max_pages", 80))
    limit = int(rules.get("max_checks_per_run", 0))
    run_counts: Counter = Counter()
    checked = 0

    def reject(ident: str, reason: str, doc: dict) -> None:
        run_counts["rejected: " + reason.split(" (")[0].split(" '")[0]] += 1
        append_jsonl(rej_path, {"id": ident, "reason": reason, "title": _first(doc.get("title")),
                                "licenseurl": _first(doc.get("licenseurl"))})
        known.add(ident)

    for query in rules.get("queries", []):
        full = f"({query}) AND {rules['filter']}" if rules.get("filter") else query
        log(f"search: {full}")
        for doc in client.search(full, rows=int(rules.get("rows_per_page", 500))):
            ident = doc.get("identifier")
            if not ident or ident in known:
                continue
            if limit and checked >= limit:
                log(f"stopping: max_checks_per_run={limit}")
                return _finish(config, run_counts, client)
            checked += 1
            if doc.get("mediatype") and doc["mediatype"] != "texts":
                reject(ident, "not a text item", doc)
                continue
            lic = licenses.classify(doc.get("licenseurl"), doc.get("rights"))
            if not lic.accepted:
                reject(ident, lic.reason, doc)
                continue
            if reason := non_zine_reason(doc, rules):
                reject(ident, reason, doc)
                continue
            try:
                pages = manifest_pages(client.manifest(ident))
            except (HTTPStatusError, json.JSONDecodeError, ValueError):
                reject(ident, "no IIIF manifest", doc)
                continue
            if not pages:
                reject(ident, "no IIIF page images", doc)
                continue
            if not (min_p <= len(pages) <= max_p):
                reject(ident, f"page count {len(pages)} outside {min_p}-{max_p}", doc)
                continue
            try:
                body, mime = client.image(pages[0]["image"], "!200,200")
                if not mime.startswith("image/") or len(body) < 200:
                    raise ValueError("not an image")
            except (HTTPStatusError, ValueError):
                reject(ident, "IIIF page image did not load", doc)
                continue
            append_jsonl(cand_path, catalog_entry(doc, lic, pages, rules.get("digitizers", [])))
            known.add(ident)
            run_counts["accepted"] += 1
            if run_counts["accepted"] % 25 == 0:
                log(f"  accepted {run_counts['accepted']} (checked {checked})")
    return _finish(config, run_counts, client)


def report(config: Config) -> dict:
    """Totals over the whole catalog, by license, country and language."""
    cands = read_jsonl(config.path("candidates"))
    rejected = read_jsonl(config.path("rejected"))
    reasons = Counter(re.sub(r"page count \d+ outside", "page count outside", r["reason"].split(" (")[0].split(" '")[0])
                      for r in rejected)
    return {
        "qualified": len(cands),
        "rejected": len(rejected),
        "by_license": dict(Counter(c["license"]["name"] for c in cands).most_common()),
        "by_country": dict(Counter(c["country"] or "(unknown)" for c in cands).most_common()),
        "by_language": dict(Counter(geo.language_name(c["original_language"]) if c["original_language"] else "(unknown)" for c in cands).most_common()),
        "flagged_for_review": [{"id": c["id"], "title": c["title"], "flags": c["flags"]} for c in cands if c["flags"]],
        "rejection_reasons": dict(reasons.most_common()),
    }


def _finish(config: Config, run_counts: Counter, client: IAClient) -> dict:
    totals = report(config)
    totals["this_run"] = dict(run_counts)
    totals["ia_requests_this_run"] = client.requests
    totals["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out = config.path("collect_report")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(totals, indent=2, ensure_ascii=False) + "\n")
    return totals
