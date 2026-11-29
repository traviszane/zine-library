"""Weekly pull request summary: every zine finished on the review branch but not yet on main.

Run: zines summary --base origin/main   (the weekly workflow puts this in the PR body).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .config import Config, load_config


def _cell(text: str, limit: int = 0) -> str:
    text = " ".join(str(text or "").split()).replace("|", "\\|")
    return (text[: limit - 1] + "…") if limit and len(text) > limit else (text or "—")


def render(zines: list[dict], rejected: list[dict] | None = None, usage: dict | None = None) -> str:
    rejected = rejected or []
    ready = [z for z in zines if not z.get("flags") or z.get("review", {}).get("approved")]
    held = [z for z in zines if z not in ready]
    lines = [
        "## New zines for the library",
        "",
        f"**{len(ready)} ready to publish**, **{len(held)} held for review**"
        + (f", {len(rejected)} rejected as not zines" if rejected else "") + ".",
        "Merging this pull request publishes the ready zines to the site and the JSON feed.",
        "Held zines stay hidden until you set `\"review\": {\"approved\": true}` in their file.",
        "",
    ]
    for title, group in (("Ready to publish", ready), ("Held for review (flags)", held)):
        if not group:
            continue
        lines += [f"### {title}", ""]
        for z in group:
            place = ", ".join(x for x in (z.get("city"), z.get("country")) if x) or "—"
            who = " / ".join(x for x in (z.get("publisher"), z.get("collective")) if x) or z.get("maker") or "—"
            lic = z.get("license", {})
            lines += [
                f"#### [{_cell(z['title'])}]({z.get('source_url', '')})",
                "",
                "| Publisher / collective | City, country | Year | License | Pages | Language |",
                "|---|---|---|---|---|---|",
                f"| {_cell(who)} | {_cell(place)} | {_cell(z.get('year'))} | "
                f"[{_cell(lic.get('name'))}]({lic.get('url', '')}) | {z.get('page_count', 0)} | "
                f"{_cell(z.get('original_language'))} |",
                "",
                f"> {_cell(z.get('about', {}).get('en', ''), 400)}",
                "",
                f"Topics: {', '.join(z.get('topics', [])) or '—'} · Vibes: {', '.join(z.get('vibes', [])) or '—'}",
                "",
            ]
            flags = z.get("flags", [])
            lines += ["**Flags:** " + ("; ".join(_cell(f) for f in flags) if flags else "none"), ""]
            dropped = z.get("processing", {}).get("ungrounded_dropped", [])
            if dropped:
                lines += [f"Blanked (not found in pages or metadata): {', '.join(dropped)}", ""]
    if rejected:
        lines += ["### Rejected by the zine check (not published)", ""]
        lines += [f"- {_cell(r['title'])} ({r['id']}): {_cell(r.get('reason'))}" for r in rejected]
        lines.append("")
    if usage:
        lines += [f"Gemini requests used this week: {sum(usage.values())} "
                  f"({', '.join(f'{d}: {n}' for d, n in sorted(usage.items()))})", ""]
    lines.append("_Translated by AI; may contain errors. Licenses are as stated by the Internet Archive uploader._")
    return "\n".join(lines) + "\n"


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def summary_from_git(base: str, config: Config | None = None) -> str:
    config = config or load_config()
    lib = config.path("library").relative_to(config.root).as_posix()
    work = config.path("work").relative_to(config.root).as_posix()
    changed = [line for line in _git("diff", "--name-only", "--diff-filter=AM", f"{base}...HEAD", "--", lib, work).splitlines()]
    zines, rejected = [], []
    for name in changed:
        path = config.root / name
        if not path.is_file():
            continue
        data = json.loads(path.read_text())
        if name.startswith(lib):
            zines.append(data)
        elif data.get("status") == "rejected":
            syn = data.get("synthesis") or {}
            rejected.append({"id": data["id"], "title": data["entry"]["title"],
                             "reason": syn.get("is_zine", {}).get("reason", "")})
    usage_path = config.path("usage")
    usage = json.loads(usage_path.read_text()) if usage_path.is_file() else {}
    recent = dict(sorted(usage.items())[-7:])
    return render(zines, rejected, recent)
