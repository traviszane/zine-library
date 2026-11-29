"""Language and country normalisation (offline, via pycountry)."""

from __future__ import annotations

import re

import pycountry

# Native names for the reader's language picker.
ENDONYMS = {
    "en": "English", "es": "Español", "pt": "Português", "fr": "Français", "de": "Deutsch",
    "it": "Italiano", "ja": "日本語", "zh": "中文（简体）", "ko": "한국어", "ar": "العربية",
}
ENGLISH_NAMES = {
    "en": "English", "es": "Spanish", "pt": "Portuguese", "fr": "French", "de": "German",
    "it": "Italian", "ja": "Japanese", "zh": "Chinese (Simplified)", "ko": "Korean", "ar": "Arabic",
}


def language_code(value) -> str:
    """Return an ISO 639-1 code (or 639-3 if no 2-letter code exists) for IA language values
    like 'eng', 'Spanish', 'es', ['spa']. Unknown -> ''."""
    if isinstance(value, list):
        value = value[0] if value else ""
    v = str(value or "").strip()
    if not v:
        return ""
    v = re.split(r"[;,/]", v)[0].strip()
    low = v.lower()
    if low in ("zh-cn", "zh-hans", "chi", "zho"):
        return "zh"
    lang = None
    try:
        if len(low) == 2:
            lang = pycountry.languages.get(alpha_2=low)
        elif len(low) == 3:
            lang = pycountry.languages.get(alpha_3=low) or pycountry.languages.get(bibliographic=low)
        if lang is None:
            lang = pycountry.languages.lookup(v)
    except LookupError:
        return ""
    if lang is None:
        return ""
    return getattr(lang, "alpha_2", None) or lang.alpha_3


def language_name(code: str) -> str:
    if code in ENGLISH_NAMES:
        return ENGLISH_NAMES[code]
    try:
        lang = pycountry.languages.lookup(code)
        return lang.name
    except LookupError:
        return code


def country_name(value: str) -> str:
    """Return the common English country name for a value, or '' if it is not a country."""
    v = (value or "").strip().strip(".")
    if not v or len(v) < 2:
        return ""
    try:
        c = pycountry.countries.lookup(v)
    except LookupError:
        return ""
    return getattr(c, "common_name", None) or c.name


def parse_coverage(coverage) -> tuple[str, str]:
    """IA 'coverage' is free text. Return (city, country) only when they are clear:
    'Argentina' -> ('', 'Argentina'); 'Rosario, Argentina' -> ('Rosario', 'Argentina')."""
    if isinstance(coverage, list):
        coverage = coverage[0] if coverage else ""
    text = (coverage or "").strip()
    if not text:
        return "", ""
    if country := country_name(text):
        return "", country
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if len(parts) >= 2 and (country := country_name(parts[-1])):
        city = parts[0] if len(parts[0]) <= 60 and not any(ch.isdigit() for ch in parts[0]) else ""
        return city, country
    return "", ""
