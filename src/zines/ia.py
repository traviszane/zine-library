"""Polite Internet Archive client: advanced search, IIIF manifests, IIIF page images.

Every request sends the User-Agent from config.toml, waits `delay` seconds between requests,
and honors Retry-After on 429/503. Tests replace `fetch` with a fake (no network).
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator

SEARCH_URL = "https://archive.org/advancedsearch.php"
MANIFEST_URL = "https://iiif.archive.org/iiif/3/{id}/manifest.json"
DETAILS_URL = "https://archive.org/details/{id}"
SEARCH_FIELDS = [
    "identifier", "title", "creator", "publisher", "date", "year", "language", "licenseurl",
    "rights", "subject", "collection", "description", "coverage", "mediatype",
]


class HTTPStatusError(Exception):
    def __init__(self, url: str, status: int):
        super().__init__(f"HTTP {status} for {url}")
        self.url, self.status = url, status


Fetch = Callable[[str], tuple[int, str, bytes]]  # url -> (status, content_type, body)


def urllib_fetch(user_agent: str, timeout: float = 60.0) -> Fetch:
    def fetch(url: str) -> tuple[int, str, bytes]:
        req = urllib.request.Request(url, headers={"User-Agent": user_agent})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.headers.get("Content-Type", ""), r.read()
        except urllib.error.HTTPError as e:
            retry_after = e.headers.get("Retry-After", "") if e.headers else ""
            return e.code, f"retry-after={retry_after}", b""
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            return 0, "", b""

    return fetch


class IAClient:
    def __init__(self, fetch: Fetch, delay: float = 1.0, *, sleep=time.sleep, max_retries: int = 4):
        self._fetch = fetch
        self.delay = delay
        self._sleep = sleep
        self.max_retries = max_retries
        self.requests = 0
        self._last = 0.0

    @classmethod
    def from_config(cls, config) -> "IAClient":
        c = config.section("collect")
        return cls(urllib_fetch(c["user_agent"]), float(c.get("delay", 1.0)))

    def get(self, url: str) -> tuple[str, bytes]:
        for attempt in range(self.max_retries + 1):
            if self.delay:
                wait = self.delay - (time.monotonic() - self._last)
                if wait > 0:
                    self._sleep(wait)
            self._last = time.monotonic()
            self.requests += 1
            status, ctype, body = self._fetch(url)
            if status == 200:
                return ctype, body
            if status in (0, 429, 500, 502, 503, 504) and attempt < self.max_retries:
                retry_after = ctype.split("retry-after=")[-1] if "retry-after=" in ctype else ""
                pause = float(retry_after) if retry_after.isdigit() else min(5 * 2**attempt, 120)
                self._sleep(pause)
                continue
            raise HTTPStatusError(url, status)
        raise HTTPStatusError(url, -1)  # pragma: no cover

    def get_json(self, url: str) -> dict:
        return json.loads(self.get(url)[1])

    # --- search -------------------------------------------------------------------------------
    def search(self, query: str, rows: int = 500) -> Iterator[dict]:
        page = 1
        seen = 0
        while True:
            params = [("q", query), ("rows", rows), ("page", page), ("output", "json"), ("sort[]", "identifier asc")]
            params += [("fl[]", f) for f in SEARCH_FIELDS]
            data = self.get_json(f"{SEARCH_URL}?{urllib.parse.urlencode(params)}")
            docs = data.get("response", {}).get("docs", [])
            total = data.get("response", {}).get("numFound", 0)
            yield from docs
            seen += len(docs)
            if not docs or seen >= total:
                return
            page += 1

    # --- IIIF ---------------------------------------------------------------------------------
    def manifest(self, identifier: str) -> dict:
        return self.get_json(MANIFEST_URL.format(id=urllib.parse.quote(identifier)))

    def image(self, service: str, size: str = "!1400,1400") -> tuple[bytes, str]:
        """A page image. Falls back to the full-size image (IIIF refuses to upscale scans smaller
        than the requested box, with HTTP 400), then to the same file from archive.org's
        download service."""
        urls = [image_url(service, size)]
        if size != "max":
            urls.append(image_url(service, "max"))
        if alt := archive_jpg(service):
            urls.append(alt)
        error: HTTPStatusError | None = None
        for url in urls:
            try:
                ctype, body = self.get(url)
                return body, (ctype.split(";")[0] if ctype and "retry-after" not in ctype else "") or "image/jpeg"
            except HTTPStatusError as exc:
                error = exc
        raise error  # type: ignore[misc]


def image_url(service: str, size: str) -> str:
    return f"{service}/full/{size}/0/default.jpg"


def archive_jpg(service: str) -> str | None:
    """The same page file from archive.org's download service, built from the IIIF image id
    (<item>/<zip>/<file inside the zip>)."""
    if "/iiif/3/" not in service:
        return None
    parts = urllib.parse.unquote(service.split("/iiif/3/", 1)[1]).split("/")
    if len(parts) < 3:
        return None
    q = lambda s: urllib.parse.quote(s, safe="")
    return f"https://archive.org/download/{q(parts[0])}/{q(parts[1])}/{q('/'.join(parts[2:]))}&ext=jpg"


def manifest_pages(manifest: dict) -> list[dict]:
    """Extract pages from a IIIF Presentation v3 manifest: label, image service id, size."""
    pages = []
    for n, canvas in enumerate(manifest.get("items", []), 1):
        try:
            body = canvas["items"][0]["items"][0]["body"]
        except (KeyError, IndexError, TypeError):
            continue
        services = body.get("service") or []
        service = services[0].get("id") or services[0].get("@id") if services else None
        if not service:
            continue
        label = canvas.get("label", {})
        label = next(iter(label.values()), [""])[0] if isinstance(label, dict) and label else str(n)
        pages.append(
            {"n": len(pages) + 1, "label": str(label), "image": service,
             "width": canvas.get("width") or body.get("width"), "height": canvas.get("height") or body.get("height")}
        )
    return pages
