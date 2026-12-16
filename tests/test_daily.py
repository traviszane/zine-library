import json
from datetime import date

import pytest

from zines import daily
from zines.config import load_config

from conftest import FakeIA, candidate, ia_client, manifest, write_candidates, write_config

DAY = date(2026, 11, 29)


def setup_zines(project, *entries):
    write_candidates(project, list(entries))
    return FakeIA({}, {e["id"]: manifest(e["id"], e["page_count"]) for e in entries})


def run(fake_ia, today=DAY):
    return daily.run(today=today, ia=ia_client(fake_ia), log=lambda *a: None)


def record(project, zid):
    return json.loads((project / "library/zines" / f"{zid}.json").read_text())


def test_full_zine_pages_topics_vibes_about_translations(project, gemini):
    ia = setup_zines(project, candidate("z1", pages=14))
    report = run(ia)
    z = record(project, "z1")
    # 14 pages / 6 per batch = 3 reading requests, 1 synthesis, 1 screen, 1 notes,
    # 9 languages (Spanish skipped) / 3 per request = 3 translation requests
    names = [n for n, _ in gemini.calls]
    assert names.count("read_pages") == 3 and names.count("synthesize") == 1 and names.count("translate") == 3
    assert names.count("translate_notes") == 1
    assert [imgs for n, imgs in gemini.calls if n == "read_pages"] == [6, 6, 2]
    assert report["requests_this_run"] == 9 == z["processing"]["requests_used"]
    assert z["text"]["es"][0].startswith("p1: ") and len(z["text"]["es"]) == 14
    assert set(z["text"]) == {"es", "en", "pt", "fr", "de", "it", "ja", "zh", "ko", "ar"}
    assert z["text"]["ja"][3].startswith("[Japanese] p4:")
    assert z["topics"] == ["Music & Punk"]  # unknown topics dropped
    assert z["vibes"] == ["gritty", "urgent", "nostalgic"]  # max 3, curated only
    assert z["about"]["en"].startswith("Made in Rosario") and z["about"]["es"] == "[Spanish] about"
    assert z["about"]["fr"] == "[French] about" and z["description"]["ko"] == "한국어 설명"
    assert set(z["about"]) == set(z["languages"])
    assert z["city"] == "Rosario" and z["year"] == "1999"
    assert z["flags"] == [] and z["review"]["approved"] is True
    assert z["languages"] == sorted(["es", "en", "pt", "fr", "de", "it", "ja", "zh", "ko", "ar"])
    # three languages per translate request, each language asked for once
    translate_prompts = [p for p in gemini.prompts if p.startswith("Translate this independent zine")]
    asked = [l["code"] for p in translate_prompts
             for l in json.loads(p.split("Languages (code and name): ", 1)[1].split("\n", 1)[0])]
    assert sorted(asked) == sorted(["en", "pt", "fr", "de", "it", "ja", "zh", "ko", "ar"])


def test_grounding_blanks_guessed_fields(project, gemini):
    gemini.synth_origin = {"publisher": "Punk Press Ltd", "collective": "Los Inventados", "city": "Berlin",
                           "country": "Argentina", "year": "1987"}
    ia = setup_zines(project, candidate("z1", pages=4))
    run(ia)
    z = record(project, "z1")
    assert z["collective"] == "" and z["year"] == "1999"  # 1987 is not in the sources; metadata year kept
    assert z["city"] == ""  # Berlin appears nowhere
    assert z["country"] == "Argentina"  # in the metadata
    assert z["publisher"] == ""
    dropped = z["processing"]["ungrounded_dropped"]
    assert any("Berlin" in d for d in dropped) and any("1987" in d for d in dropped)


def test_grounding_unit():
    origin, dropped = daily.ground_origin({"publisher": "", "collective": "", "city": "Córdoba", "country": "", "year": "2001"},
                                          daily._norm("hecho en cordoba capital"))
    assert origin["city"] == "Córdoba" and origin["year"] == "" and dropped == ["year='2001'"]


def test_digitizing_lab_is_not_the_publisher(project, gemini):
    gemini.synth_origin = {"publisher": "HD LAB - CONICET", "collective": "", "city": "", "country": "", "year": ""}
    ia = setup_zines(project, candidate("z1", pages=4, publisher="HD LAB - CONICET"))
    run(ia)
    z = record(project, "z1")
    assert z["publisher"] == "" and z["digitized_by"] == "HD LAB - CONICET"


def test_about_with_unverified_year_is_flagged(project, gemini):
    gemini.about = "Founded in 1977, this zine came out of Rosario."
    ia = setup_zines(project, candidate("z1", pages=4))
    run(ia)
    z = record(project, "z1")
    assert any("1977" in f for f in z["flags"]) and z["review"]["approved"] is False


def test_content_flag_holds_zine_for_review(project, gemini):
    gemini.content = {"personal_info": True, "notes": "page 2 prints a home phone number"}
    ia = setup_zines(project, candidate("z1", pages=4))
    run(ia)
    z = record(project, "z1")
    assert any("personal info" in f and "phone" in f for f in z["flags"])
    assert z["review"]["approved"] is False


def test_not_a_zine_is_rejected_before_translation(project, gemini):
    gemini.verdict = "not_zine"
    ia = setup_zines(project, candidate("z1", pages=4))
    report = run(ia)
    assert report["zines"][0]["status"] == "rejected"
    assert not (project / "library/zines/z1.json").exists()
    assert "translate" not in [n for n, _ in gemini.calls]


def test_long_zine_is_split_to_fit_output_limit(project, gemini, monkeypatch):
    write_config(project, provider="scripted", max_output_tokens=2000)  # ~2500 chars per part
    gemini.page_text = "x" * 900
    ia = setup_zines(project, candidate("long", pages=20))
    run(ia)
    z = record(project, "long")
    assert all(t.startswith("[English]") for t in z["text"]["en"]) and len(z["text"]["en"]) == 20
    # each request's estimated output (3 languages) stays under output_fill x max_output_tokens
    requests = [p for p in gemini.prompts if p.startswith("Translate this independent zine")]
    assert len(requests) > 3
    for p in requests:
        langs = json.loads(p.split("Languages (code and name): ", 1)[1].split("\n", 1)[0])
        pages = json.loads(p.split("Pages (JSON):\n", 1)[1].split("\n\nReturn JSON", 1)[0])
        assert sum(len(x["text"]) + 40 for x in pages) / 2.5 * len(langs) <= 2000 * 0.75


def test_untranslated_about_notes_are_retried_only_for_missing_languages(project, gemini):
    gemini.untranslated_notes = {"ja", "es"}  # model echoes the English text back
    ia = setup_zines(project, candidate("z1", pages=4))
    run(ia)
    w = json.loads((project / "data/work/z1.json").read_text())
    assert "untranslated notes" in w["errors"]["notes"][0] and "ja" in w["errors"]["notes"][0]
    assert not (project / "library/zines/z1.json").exists()
    gemini.untranslated_notes = set()
    run(ia, date(2026, 11, 30))
    notes_prompts = [p for p in gemini.prompts if p.startswith("Translate two short texts")]
    assert '"code": "ja"' in notes_prompts[-1] and '"code": "fr"' not in notes_prompts[-1]
    z = record(project, "z1")
    assert z["about"]["ja"] == "日本語の紹介" and z["about"]["es"] == "[Spanish] about"


def test_translated_check():
    assert not daily.translated("Same text", "Same text", "fr")
    assert not daily.translated("Made in Rosario", "x", "ja")
    assert daily.translated("ロサリオで作られた", "Made in Rosario", "ja")
    assert daily.translated("Fait à Rosario", "Made in Rosario", "fr")


def test_plan_parts_single_part_when_small(project):
    pages = [{"page": i, "text": "hola"} for i in range(1, 9)]
    assert daily.plan_parts(pages, load_config()) == [list(range(1, 9))]


def test_plan_parts_uses_output_fill(project):
    write_config(project, provider="scripted", max_output_tokens=1000)
    # 4 * (400 + 40) / 2.5 = 704 tokens: fits under output_fill = 0.75 (750 tokens)
    pages = [{"page": i, "text": "x" * 400} for i in range(1, 5)]
    assert daily.plan_parts(pages, load_config()) == [[1, 2, 3, 4]]


def test_daily_cap_stops_and_queues_then_resumes(project, gemini):
    write_config(project, provider="scripted", cap=6)
    ia = setup_zines(project, candidate("z1", pages=12))
    first = run(ia)
    assert first["requests_this_run"] == 6 and "cap" in first["stopped"]
    assert first["queued"] == ["z1"]
    assert not (project / "library/zines/z1.json").exists()
    # Same day: nothing left in the allowance.
    again = run(ia)
    assert again["requests_this_run"] == 0
    # Next day: resumes where it stopped (no re-reading), finishes (2 read + 1 synth + 1 screen + 1 notes + 3 translate = 8).
    nxt = run(ia, date(2026, 11, 30))
    assert nxt["requests_this_run"] == 2
    assert record(project, "z1")["processing"]["requests_used"] == 8
    usage = json.loads((project / "data/usage/requests.json").read_text())
    assert usage == {"2026-11-29": 6, "2026-11-30": 2}
    runs = (project / "data/usage/runs.jsonl").read_text().splitlines()
    assert len(runs) == 3 and json.loads(runs[0])["requests_this_run"] == 6


def test_retries_count_toward_the_cap(project, gemini, monkeypatch):
    from zines import ai
    from zines.providers import PROVIDERS, RateLimitError

    write_config(project, provider="flaky", cap=3, max_retries=5, base_delay=0, max_delay=0)
    monkeypatch.setattr(ai, "_sleep", lambda s: None)

    def flaky(prompt, **kw):
        raise RateLimitError("429")

    monkeypatch.setitem(PROVIDERS, "flaky", flaky)
    monkeypatch.setenv("APP_PROVIDER", "flaky")
    ia = setup_zines(project, candidate("z1", pages=4))
    report = run(ia)
    assert report["requests_this_run"] == 3 and "cap" in report["stopped"]


def test_invalid_output_is_retried_next_run_then_marked_failed(project, gemini):
    gemini.fail_prompts = {"synthesize"}
    ia = setup_zines(project, candidate("z1", pages=4))
    for day in (29, 30):
        run(ia, date(2026, 11, day))
    w = json.loads((project / "data/work/z1.json").read_text())
    assert w["status"] == "translating" or len(w["errors"]["synthesize"]) == 2
    run(ia, date(2026, 12, 1))
    w = json.loads((project / "data/work/z1.json").read_text())
    assert w["status"] == "failed" and len(w["errors"]["synthesize"]) == 3


def test_max_four_zines_per_run(project, gemini):
    ia = setup_zines(project, *[candidate(f"z{i}", pages=4) for i in range(6)])
    report = run(ia)
    assert len(report["zines"]) == 4
    assert len(list((project / "library/zines").glob("*.json"))) == 4


def test_fake_provider_is_a_dry_run(project):
    write_candidates(project, [candidate("z1")])
    report = daily.run(today=DAY, ia=ia_client(FakeIA({}, {})), log=lambda *a: None)
    assert "dry run" in report["note"]
    assert not (project / "data/work").exists()


def test_partial_translation_keeps_pages_and_queues_the_rest(project, gemini):
    gemini.short_translations = 1
    ia = setup_zines(project, candidate("z1", pages=6))
    report = run(ia)
    assert report["zines"][0]["status"] == "done"
    w = json.loads((project / "data/work/z1.json").read_text())
    assert not w.get("errors")
    # English came back with pages 1-3 only; it rides along with the next group for pages 4-6
    requests = [p for p in gemini.prompts if p.startswith("Translate this independent zine")]
    groups = [[l["code"] for l in json.loads(p.split("Languages (code and name): ", 1)[1].split("\n", 1)[0])] for p in requests]
    assert groups == [["en", "pt", "fr"], ["en", "de", "it"], ["ja", "zh", "ko"], ["ar"]]
    text = record(project, "z1")["text"]
    assert len(text) == 10 and all(len(pages) == 6 and all(pages) for pages in text.values())


def test_internet_archive_outage_pauses_one_zine_not_the_run(project, gemini):
    ia = setup_zines(project, candidate("z1", pages=4), candidate("z2", pages=4))
    from zines.ia import IAClient

    def flaky(url):
        if "z1" in url and "default.jpg" in url:
            return 503, "", b""
        return ia(url)

    client = IAClient(flaky, delay=0, sleep=lambda s: None, max_retries=0)
    report = daily.run(today=DAY, ia=client, log=lambda *a: None)
    statuses = {z["id"]: z["status"] for z in report["zines"]}
    assert statuses == {"z1": "reading", "z2": "done"}
    assert "fetch" in json.loads((project / "data/work/z1.json").read_text())["errors"]


@pytest.mark.parametrize("kind", ["hate", "right_wing"])
def test_screen_keeps_zine_out_before_translation(project, gemini, kind):
    gemini.screen = {**gemini.screen, kind: {"found": True, "reason": "page 3"}}
    ia = setup_zines(project, candidate("z1", pages=4))
    report = run(ia)
    assert report["zines"][0]["status"] == "excluded"
    assert not (project / "library/zines/z1.json").exists()
    assert not any(name in ("translate", "translate_notes") for name, _ in gemini.calls)
    w = json.loads((project / "data/work/z1.json").read_text())
    assert w["status"] == "excluded" and w["screen"][kind]["found"]


def test_finished_zines_without_a_screen_are_screened_and_hidden_if_they_fail(project, gemini):
    from zines import library

    ia = setup_zines(project, candidate("ok", pages=4), candidate("bad", pages=4))
    run(ia)
    for zid in ("ok", "bad"):  # simulate zines finished before the screen existed
        path = project / "library/zines" / f"{zid}.json"
        z = json.loads(path.read_text())
        del z["processing"]["screen"]
        path.write_text(json.dumps(z))
    assert library.published() == []  # unscreened zines never publish

    # library order is sorted by id: "bad" first, then "ok"
    answers = iter([{**gemini.screen, "right_wing": {"found": True, "reason": "p2"}}, gemini.screen])
    real = gemini.__class__.__call__

    def scripted(self, prompt, **kw):
        if kw["prompt_name"] == "screen":
            return json.dumps(next(answers))
        return real(self, prompt, **kw)

    import types
    from zines.providers import PROVIDERS
    PROVIDERS["scripted"] = types.MethodType(scripted, gemini)
    report = run(ia, date(2026, 11, 30))
    assert [(s["id"], s["status"]) for s in report["screened"]] == [("bad", "excluded"), ("ok", "screened")]
    assert [z["id"] for z in library.published()] == ["ok"]
    bad = record(project, "bad")
    assert bad["review"]["approved"] is False and bad["flags"][-1].startswith("screen: right-wing politics")


def test_small_scans_are_read_at_full_size(project):
    job = daily.Job(load_config(), None, None)
    assert job.image_size({"width": 80, "height": 95}) == "max"  # fits the test box (!100,100): IIIF won't upscale
    assert job.image_size({"width": 2000, "height": 3000}) == "!100,100"


def test_image_falls_back_to_full_size_then_archive_download():
    from zines.ia import IAClient, archive_jpg

    service = "https://iiif.archive.org/image/iiif/3/item%2FBook_jp2.zip%2FBook_jp2%2FBook_0001.jp2"
    assert archive_jpg(service) == "https://archive.org/download/item/Book_jp2.zip/Book_jp2%2FBook_0001.jp2&ext=jpg"
    asked = []

    def fetch(url):
        asked.append(url)
        return (200, "image/jpeg", b"jpg") if url.startswith("https://archive.org/download/") else (400, "", b"")

    client = IAClient(fetch, delay=0, sleep=lambda s: None, max_retries=0)
    assert client.image(service, "!1400,1400") == (b"jpg", "image/jpeg")
    assert [u.rsplit("/full/", 1)[-1] for u in asked[:2]] == ["!1400,1400/0/default.jpg", "max/0/default.jpg"]


def test_zine_whose_images_never_download_stops_taking_a_slot(project, gemini):
    from zines.ia import IAClient

    ia = setup_zines(project, candidate("z1", pages=4))
    client = IAClient(lambda url: (404, "", b"") if "default.jpg" in url or "download" in url else ia(url),
                      delay=0, sleep=lambda s: None, max_retries=0)
    for day in range(1, 6):
        daily.run(today=date(2026, 12, day), ia=client, log=lambda *a: None)
    assert json.loads((project / "data/work/z1.json").read_text())["status"] == "failed"


def test_failed_batched_translation_falls_back_to_one_language_per_request(project, gemini):
    real = gemini.__class__.__call__
    state = {"failed": False}

    def flaky(self, prompt, **kw):
        if kw["prompt_name"] == "translate" and not state["failed"]:
            state["failed"] = True
            return "not json"
        return real(self, prompt, **kw)

    import types
    from zines.providers import PROVIDERS
    PROVIDERS["scripted"] = types.MethodType(flaky, gemini)
    ia = setup_zines(project, candidate("z1", pages=4))
    run(ia)
    w = json.loads((project / "data/work/z1.json").read_text())
    assert w["languages_per_request"] == 1 and w["status"] == "translating"
    run(ia, date(2026, 11, 30))
    assert record(project, "z1")["text"]["ar"][0].startswith("[Arabic]")
    requests = [p for p in gemini.prompts if p.startswith("Translate this independent zine")]
    assert len(requests) == 9  # after the failed batch (not recorded by the fake): one per language


def test_cjk_note_full_of_english_names_counts_as_translated():
    note = "Ctrl-ZINE Issue 5 是由 ZINEHEAD Press 出版、~loghead 于 2023 年 3 月编纂的科技小志，来自 Ctrl-c.club 社区。"
    assert daily.translated(note, "Ctrl-ZINE Issue 5 is a tech zine.", "zh")
    assert not daily.translated("Ctrl-ZINE Issue 5 is a tech zine from the Smol Web.", "x", "zh")


def test_gemini_overload_does_not_fail_zines_and_ends_the_run(project, gemini, monkeypatch):
    from zines import ai
    monkeypatch.setattr(ai, "_sleep", lambda s: None)
    write_config(project, provider="scripted", max_retries=0, base_delay=0, max_delay=0)
    gemini.overloaded = True
    ia = setup_zines(project, *[candidate(f"z{i}", pages=4) for i in range(5)])
    for day in (1, 2, 3, 4):
        report = run(ia, date(2026, 12, day))
        assert report["stopped"] == "Gemini overloaded" and len(report["zines"]) == 2
    statuses = {json.loads(p.read_text())["status"] for p in (project / "data/work").glob("*.json")}
    assert statuses == {"reading"}  # never "failed" for an overload
    gemini.overloaded = False
    run(ia, date(2026, 12, 5))
    assert (project / "library/zines/z0.json").exists() or (project / "library/zines/z1.json").exists()


def test_pages_gemini_will_not_transcribe_are_skipped_not_fatal(project, gemini):
    gemini.blocked_pages = {7}  # second batch of 18 pages (7-12)
    ia = setup_zines(project, candidate("z1", pages=18))
    run(ia, date(2026, 12, 1))   # refused twice in the same run: skipped at once, no day-long wait
    z = record(project, "z1")
    assert z["text"]["es"][6] == "" and z["text"]["es"][0].startswith("p1:") and z["text"]["es"][12].startswith("p13:")
    assert z["review"]["approved"] is True


def test_zine_mostly_blocked_fails(project, gemini):
    gemini.blocked_pages = {1, 7}  # 2 of 3 batches
    ia = setup_zines(project, candidate("z1", pages=18))
    run(ia, date(2026, 12, 1))   # settled in one run
    assert json.loads((project / "data/work/z1.json").read_text())["status"] == "failed"


def test_step_refused_twice_fails_in_one_run(project, gemini):
    """A step Gemini refuses (e.g. PROHIBITED_CONTENT) is retried once at once, then the zine
    fails the same night instead of sitting "in progress" for days."""
    gemini.blocked_prompts = {"screen"}
    ia = setup_zines(project, candidate("z1", pages=6))
    run(ia, date(2026, 12, 1))
    w = json.loads((project / "data/work/z1.json").read_text())
    assert w["status"] == "failed" and len(w["errors"]["screen"]) == 2


def test_zine_stuck_for_days_is_set_aside(project, gemini):
    """Self-healing: instead of the health check failing the run, a zine still in progress after
    `give_up_after_days` is marked failed and the queue moves on."""
    from datetime import datetime, timedelta, timezone
    gemini.blocked_pages = {1}
    ia = setup_zines(project, candidate("z1", pages=6))
    run(ia, date(2026, 12, 1))
    path = project / "data/work/z1.json"
    w = json.loads(path.read_text())
    w["status"] = "reading"
    w["started_at"] = (datetime.now(timezone.utc) - timedelta(days=9)).isoformat(timespec="seconds")
    path.write_text(json.dumps(w))
    run(ia, date(2026, 12, 2))
    w = json.loads(path.read_text())
    assert w["status"] == "failed" and "gave_up" in w
