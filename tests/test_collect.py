import json

from zines import collect
from zines.config import load_config

from conftest import FakeIA, doc, ia_client, manifest


def run_fake(project):
    docs_zines = [
        doc("good-zine", "Bash The Fash 1", coverage="Rosario, Argentina", publisher="HD LAB - CONICET"),
        doc("nd-zine", "ND Zine", license="https://creativecommons.org/licenses/by-nc-nd/4.0/"),
        doc("unknown-license", "Weird License", license="https://example.org/my-license"),
        doc("missing-license", "No License", license=None),
        doc("thesis", "Punk subcultures: a doctoral thesis", subject=["zines", "thesis"]),
        doc("uni-newsletter", "Department Newsletter", subject=["newsletter"], publisher="University of Somewhere"),
        doc("gov-doc", "Report", collection=["governmentpublications"]),
        doc("no-iiif", "No Manifest"),
        doc("no-images", "Manifest Without Images"),
        doc("too-short", "Flyer"),
        doc("too-long", "Phone Book"),
        doc("broken-image", "Broken Image"),
    ]
    docs_fanzine = [
        doc("good-zine", "Bash The Fash 1"),  # duplicate across queries
        doc("flagged-zine", "Ported License Zine", license="http://creativecommons.org/licenses/by-sa/2.5/ar/",
            language="eng", coverage="Somewhere Else"),
        doc("punk-newsletter", "Punk Newsletter", subject=["newsletter", "punk"], publisher="Some Kids"),
    ]
    fake = FakeIA(
        {"collection:zines": docs_zines, "subject:fanzine": docs_fanzine},
        {"good-zine": manifest("good-zine", 16), "no-images": manifest("no-images", 10, with_images=False),
         "too-short": manifest("too-short", 2), "too-long": manifest("too-long", 120),
         "broken-image": manifest("broken-image", 12), "flagged-zine": manifest("flagged-zine", 20),
         "punk-newsletter": manifest("punk-newsletter", 8)},
        broken_images={"broken-image"},
    )
    result = collect.run(client=ia_client(fake), config=load_config(), log=lambda *a: None)
    return fake, result


def test_collector_accepts_only_licensed_iiif_zines(project):
    fake, result = run_fake(project)
    cands = {c["id"]: c for c in map(json.loads, (project / "data/catalog/candidates.jsonl").read_text().splitlines())}
    assert set(cands) == {"good-zine", "flagged-zine", "punk-newsletter"}
    rejected = {r["id"]: r["reason"] for r in map(json.loads, (project / "data/catalog/rejected.jsonl").read_text().splitlines())}
    assert "NoDerivatives" in rejected["nd-zine"]
    assert "unknown license" in rejected["unknown-license"]
    assert "missing license" in rejected["missing-license"]
    assert "thesis" in rejected["thesis"]
    assert "institutional newsletter" in rejected["uni-newsletter"]
    assert "excluded collection" in rejected["gov-doc"]
    assert rejected["no-iiif"] == "no IIIF manifest"
    assert rejected["no-images"] == "no IIIF page images"
    assert "outside 4-80" in rejected["too-short"] and "outside 4-80" in rejected["too-long"]
    assert rejected["broken-image"] == "IIIF page image did not load"
    # No IIIF requests for items rejected on license or metadata.
    assert not any("nd-zine" in u or "thesis" in u for u in fake.urls if "iiif" in u)
    assert result["qualified"] == 3


def test_catalog_entry_fields(project):
    run_fake(project)
    cands = {c["id"]: c for c in map(json.loads, (project / "data/catalog/candidates.jsonl").read_text().splitlines())}
    good = cands["good-zine"]
    assert good["title"] == "Bash The Fash 1"
    assert (good["city"], good["country"], good["year"], good["original_language"]) == ("Rosario", "Argentina", "1999", "es")
    assert good["page_count"] == 16
    assert good["publisher"] == "" and good["digitized_by"] == "HD LAB - CONICET"
    assert good["license"]["url"] == "https://creativecommons.org/publicdomain/zero/1.0/"
    assert good["manifest_url"].endswith("/good-zine/manifest.json")
    assert good["source_url"] == "https://archive.org/details/good-zine"
    assert good["description_raw"] == "Fanzine hecho en Argentina"
    flagged = cands["flagged-zine"]
    assert flagged["country"] == "" and flagged["city"] == ""  # unclear coverage stays blank
    assert any("ported" in f for f in flagged["flags"])


def test_collector_is_incremental_and_reports(project):
    fake, _ = run_fake(project)
    first = len(fake.urls)
    fake2, result = run_fake(project)
    assert not any("iiif" in u for u in fake2.urls)  # every id already known
    assert result["qualified"] == 3
    assert result["by_license"]["CC0 1.0 (public domain dedication)"] == 2
    assert result["by_country"]["Argentina"] == 2
    assert result["by_language"]["Spanish"] == 2
    assert [f["id"] for f in result["flagged_for_review"]] == ["flagged-zine"]
    assert first > 0
    assert (project / "data/catalog/collect_report.json").is_file()


def test_ia_client_honors_retry_after():
    from zines.ia import IAClient

    calls, sleeps = [], []

    def fetch(url):
        calls.append(url)
        return (429, "retry-after=7", b"") if len(calls) == 1 else (200, "application/json", b"{}")

    client = IAClient(fetch, delay=0, sleep=sleeps.append)
    assert client.get_json("https://archive.org/x") == {}
    assert sleeps == [7.0] and len(calls) == 2
