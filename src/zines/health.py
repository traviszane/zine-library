"""`zines health`: is the pipeline still turning out zines on its own?

Runs at the end of every daily job. When something is wrong it prints the problems, writes them
to the GitHub Actions run summary and exits 1, which marks the run failed. GitHub emails the
owner about failed runs, so a stall gets noticed without anyone checking in.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from . import library
from .collect import read_jsonl
from .config import Config, load_config

IN_PROGRESS = ("reading", "translating")


def _when(value: str) -> datetime | None:
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def check(config: Config | None = None, now: datetime | None = None) -> dict:
    config = config or load_config()
    now = now or datetime.now(timezone.utc)
    h = config.section("health")
    quiet_days = int(h.get("max_days_without_new_zines", 3))
    min_requests = int(h.get("min_requests_per_day", 50))
    stuck_days = int(h.get("max_days_in_progress", 7))
    min_backlog = int(h.get("min_backlog", 30))
    max_fail = float(h.get("max_failure_share", 0.4))

    runs = read_jsonl(config.path("runs")) if config.path("runs").is_file() else []
    usage_path = config.path("usage")
    usage = json.loads(usage_path.read_text()) if usage_path.is_file() else {}
    work_dir = config.path("work")
    work = [json.loads(p.read_text()) for p in sorted(work_dir.glob("*.json"))] if work_dir.is_dir() else []
    zines = library.load_all(config.path("library"))
    live = [z for z in zines if library.publishable(z, config)]
    started = {w["id"] for w in work}
    backlog = sum(1 for c in read_jsonl(config.path("candidates")) if c["id"] not in started) \
        if config.path("candidates").is_file() else 0

    problems: list[str] = []
    first = _when(runs[0]["started_at"]) if runs else None
    established = first is not None and now - first >= timedelta(days=quiet_days)

    # 1. New zines keep arriving.
    added = [z for z in zines if (d := _when(z.get("processing", {}).get("processed_at", ""))) and now - d <= timedelta(days=quiet_days)]
    if established and not added and backlog:
        problems.append(f"No new zines finished in {quiet_days} days ({backlog} waiting in the catalog).")

    # 2. The daily allowance gets used (a stuck queue leaves it idle).
    days = [(now - timedelta(days=i)).date().isoformat() for i in range(1, 4)]
    if established and backlog and all(usage.get(d, 0) < min_requests for d in days):
        used = ", ".join(f"{d}: {usage.get(d, 0)}" for d in days)
        problems.append(f"Gemini requests stayed under {min_requests}/day for 3 days ({used}): something is stuck or runs are being skipped.")

    # 3. Runs happen (GitHub sometimes delays or skips scheduled runs).
    starts = [d for r in runs if (d := _when(r.get("started_at", "")))]
    if starts and now - max(starts) > timedelta(hours=36):
        problems.append(f"No daily run since {max(starts):%Y-%m-%d %H:%M} UTC.")

    # 4. Nothing sits in the queue forever.
    stuck = [w["id"] for w in work if w["status"] in IN_PROGRESS
             and (d := _when(w.get("started_at", ""))) and now - d > timedelta(days=stuck_days)]
    if stuck:
        problems.append(f"In progress for over {stuck_days} days: {', '.join(stuck)}.")

    # 5. Most zines succeed.
    recent = [w for w in work if (d := _when(w.get("updated_at", ""))) and now - d <= timedelta(days=7)
              and w["status"] in ("done", "failed")]
    failed = [w["id"] for w in recent if w["status"] == "failed"]
    if len(failed) >= 3 and len(failed) / len(recent) > max_fail:
        problems.append(f"{len(failed)} of {len(recent)} zines finished this week failed: {', '.join(failed)}.")

    # 6. There is something left to read.
    if work and backlog < min_backlog:
        problems.append(f"Only {backlog} zines left in the catalog to process; the collector may have stopped finding new ones.")

    return {
        "ok": not problems, "problems": problems, "checked_at": now.isoformat(timespec="seconds"),
        "live": len(live), "finished": len(zines), "added_last_days": len(added), "backlog": backlog,
        "in_progress": sum(1 for w in work if w["status"] in IN_PROGRESS),
        "failed": sum(1 for w in work if w["status"] == "failed"),
        "requests": {d: usage.get(d, 0) for d in reversed(days)},
    }


def report_markdown(result: dict) -> str:
    lines = ["## Zine Room health: " + ("OK" if result["ok"] else "NEEDS A LOOK"), ""]
    lines += [f"- {p}" for p in result["problems"]] + ([""] if result["problems"] else [])
    lines += [
        f"- Live on the site: {result['live']} (finished: {result['finished']})",
        f"- New in the last few days: {result['added_last_days']}",
        f"- In progress: {result['in_progress']}, failed (all time): {result['failed']}",
        f"- Waiting in the catalog: {result['backlog']}",
        "- Gemini requests by day: " + ", ".join(f"{d} {n}" for d, n in result["requests"].items()),
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    result = check()
    text = report_markdown(result)
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as f:
            f.write(text)
    return 0 if result["ok"] else 1
