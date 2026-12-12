import json
from datetime import datetime, timedelta, timezone

from zines import health
from zines.config import load_config

from conftest import candidate, write_candidates
from test_library import put, zine

NOW = datetime(2026, 12, 12, 18, 0, tzinfo=timezone.utc)


def setup(project, *, runs_days=10, last_run_hours=3, usage=100, added_days_ago=1, work=(), backlog=100):
    data = project / "data"
    (data / "usage").mkdir(parents=True, exist_ok=True)
    runs = [{"started_at": (NOW - timedelta(days=runs_days)).isoformat()},
            {"started_at": (NOW - timedelta(hours=last_run_hours)).isoformat()}]
    (data / "usage/runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in runs))
    days = {(NOW - timedelta(days=i)).date().isoformat(): usage for i in range(0, 5)}
    (data / "usage/requests.json").write_text(json.dumps(days))
    z = zine("z1")
    z["processing"]["processed_at"] = (NOW - timedelta(days=added_days_ago)).isoformat()
    put(project, z)
    (data / "work").mkdir(parents=True, exist_ok=True)
    for w in work:
        (data / "work" / f"{w['id']}.json").write_text(json.dumps(w))
    write_candidates(project, [candidate(f"c{i}") for i in range(backlog)])


def test_healthy(project):
    setup(project)
    result = health.check(load_config(), NOW)
    assert result["ok"] and result["live"] == 1 and result["backlog"] == 100
    assert "OK" in health.report_markdown(result)


def test_no_new_zines_and_idle_allowance_are_problems(project):
    setup(project, usage=10, added_days_ago=5)
    problems = health.check(load_config(), NOW)["problems"]
    assert any("No new zines" in p for p in problems) and any("under 50/day" in p for p in problems)


def test_skipped_runs_stuck_zines_failures_and_low_backlog(project):
    old = (NOW - timedelta(days=9)).isoformat()
    fresh = (NOW - timedelta(days=1)).isoformat()
    work = [{"id": "stuck", "status": "reading", "started_at": old, "updated_at": fresh}] + \
           [{"id": f"f{i}", "status": "failed", "started_at": fresh, "updated_at": fresh} for i in range(3)] + \
           [{"id": "d1", "status": "done", "started_at": fresh, "updated_at": fresh}]
    setup(project, last_run_hours=50, work=work, backlog=10)
    problems = " | ".join(health.check(load_config(), NOW)["problems"])
    for text in ("No daily run since", "In progress for over 7 days: stuck", "3 of 4 zines", "Only 10 zines left"):
        assert text in problems


def test_new_project_is_not_flagged_for_slow_start(project):
    setup(project, runs_days=1, usage=10, added_days_ago=5)
    assert health.check(load_config(), NOW)["ok"]


def test_cli_exit_code(project, monkeypatch, tmp_path):
    setup(project, usage=10, added_days_ago=5)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(health, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: NOW),
                                                         "fromisoformat": staticmethod(datetime.fromisoformat)}))
    assert health.main() == 1
    assert "NEEDS A LOOK" in summary.read_text()
