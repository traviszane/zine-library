"""License rules. Only licenses that allow translation (derivatives) are accepted.

Accepted: CC0, public domain (mark), CC BY, CC BY-SA, CC BY-NC, CC BY-NC-SA.
Rejected: any NoDerivatives (ND) license, unknown licenses, missing licenses.

Internet Archive license data is typed by uploaders, so the URL is kept exactly as stated and
anything unclear becomes a flag for human review (flagged zines are held, not published).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

ACCEPTED = {
    "cc0": "CC0 1.0 (public domain dedication)",
    "pd": "Public Domain Mark",
    "by": "CC BY",
    "by-sa": "CC BY-SA",
    "by-nc": "CC BY-NC",
    "by-nc-sa": "CC BY-NC-SA",
}

_CC = re.compile(
    r"^https?://(?:www\.)?creativecommons\.org/licenses/"
    r"(?P<type>[a-z-]+)(?:/(?P<version>\d+(?:\.\d+)?))?(?:/(?P<port>[a-z]{2}(?:-[a-z]+)?))?"
    r"(?:/(?:deed(?:\.[a-zA-Z_-]+)?|legalcode(?:\.[a-zA-Z_-]+)?)?)?/?$",
    re.IGNORECASE,
)
_CC0 = re.compile(r"^https?://(?:www\.)?creativecommons\.org/publicdomain/zero/1\.0(?:/.*)?$", re.I)
_PDM = re.compile(r"^https?://(?:www\.)?creativecommons\.org/publicdomain/mark/1\.0(?:/.*)?$", re.I)
_CONFLICT_WORDS = re.compile(r"all rights reserved|no deriv|do not (?:copy|reproduce|translate)|without permission", re.I)


@dataclass
class License:
    url: str  # exactly as stated by the uploader
    code: str | None  # one of ACCEPTED, or None when rejected
    reason: str = ""  # why it was rejected
    flags: list[str] = field(default_factory=list)

    @property
    def accepted(self) -> bool:
        return self.code is not None

    @property
    def name(self) -> str:
        if not self.code:
            return ""
        version = _version(self.url)
        return ACCEPTED[self.code] + (f" {version}" if version and self.code not in ("cc0", "pd") else "")

    def as_dict(self) -> dict:
        return {"url": self.url, "code": self.code, "name": self.name, "flags": list(self.flags)}


def _version(url: str) -> str | None:
    m = _CC.match(url.strip())
    return m.group("version") if m else None


def classify(licenseurl, rights: str | list | None = None) -> License:
    """Classify the uploader-stated license. `licenseurl` may be a string, list or None."""
    urls = [u for u in (licenseurl if isinstance(licenseurl, list) else [licenseurl]) if u and str(u).strip()]
    if not urls:
        return License(url="", code=None, reason="missing license")
    raw = str(urls[0])
    flags: list[str] = []
    if len(set(map(str, urls))) > 1:
        flags.append(f"several licenses stated: {', '.join(map(str, urls))}")
    url = raw.strip()
    if url != raw:
        flags.append("license URL has surrounding whitespace")

    if _CC0.match(url):
        code = "cc0"
    elif _PDM.match(url):
        code = "pd"
    elif m := _CC.match(url):
        kind = m.group("type").lower()
        if "nd" in kind.split("-"):
            return License(url=raw, code=None, reason="NoDerivatives license (translation not allowed)")
        if kind not in ACCEPTED:
            return License(url=raw, code=None, reason=f"unknown Creative Commons license type '{kind}'")
        code = kind
        if not m.group("version"):
            flags.append("license URL has no version number")
        if m.group("port"):
            flags.append(f"jurisdiction-ported license ({m.group('port')}); check its terms")
    else:
        return License(url=raw, code=None, reason="unknown license (not a recognised Creative Commons URL)")

    rights_text = " ".join(rights) if isinstance(rights, list) else (rights or "")
    if _CONFLICT_WORDS.search(rights_text):
        flags.append(f"rights statement may conflict with the license: {rights_text[:200]!r}")
    return License(url=raw, code=code, flags=flags)


def allows_derivatives(code: str | None) -> bool:
    return code in ACCEPTED


def share_alike(code: str | None) -> bool:
    return bool(code) and code.endswith("sa")
