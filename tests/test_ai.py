import json

import jsonschema
import pytest

from zines import ai
from zines.providers import PROVIDERS, RateLimitError

from conftest import write_config


# --- prompt filling ---------------------------------------------------------

def test_fill_replaces_placeholders():
    assert ai._fill("Hi {name}, {n} items", {"name": "Ana", "n": 3}) == "Hi Ana, 3 items"


def test_fill_json_encodes_non_strings_and_leaves_json_braces():
    out = ai._fill('Data: {data}\nShape: {"a": 1}', {"data": {"x": [1, 2]}})
    assert out == 'Data: {"x": [1, 2]}\nShape: {"a": 1}'


def test_fill_missing_input_raises():
    with pytest.raises(KeyError, match="name"):
        ai._fill("Hi {name}", {})


def test_missing_prompt_file_raises(project):
    with pytest.raises(FileNotFoundError):
        ai.ask("does_not_exist", {})


# --- fake provider ----------------------------------------------------------

def test_fake_provider_text(project):
    assert ai.ask("hello", {"name": "world"}).strip() == "Hello from the fake provider!"


TR = {"source_language": "Spanish", "languages": [{"code": "en", "name": "English"}], "title": "t", "pages": []}


def test_fake_provider_json_validated(project):
    result = ai.ask("translate", TR, "translation")
    assert result["translations"][0]["pages"][1]["text"].startswith("Made in Rosario")


def test_images_and_budget_reach_the_provider(project, monkeypatch):
    from zines.budget import Budget, CapReached

    seen = {}
    monkeypatch.setitem(PROVIDERS, "spy", lambda prompt, **kw: seen.update(kw) or "ok")
    monkeypatch.setenv("APP_PROVIDER", "spy")
    budget = Budget(cap=1)
    assert ai.ask("hello", {"name": "x"}, images=[(b"jpg", "image/jpeg")], budget=budget) == "ok"
    assert seen["images"] == [(b"jpg", "image/jpeg")] and budget.used == 1
    with pytest.raises(CapReached):
        ai.ask("hello", {"name": "x"}, budget=budget)


def test_unknown_provider(project, monkeypatch):
    monkeypatch.setenv("APP_PROVIDER", "nope")
    with pytest.raises(ValueError, match="Unknown provider"):
        ai.ask("hello", {"name": "x"})


# --- schema validation ------------------------------------------------------

@pytest.fixture
def reply(monkeypatch):
    """Make the provider return whatever text the test sets."""
    box = {"text": ""}
    monkeypatch.setitem(PROVIDERS, "canned", lambda prompt, **kw: box["text"])
    monkeypatch.setenv("APP_PROVIDER", "canned")
    return box


GOOD = {"translations": [{"language": "en", "pages": [{"page": 1, "text": "hi"}]}]}


def test_valid_json_passes(project, reply):
    reply["text"] = json.dumps(GOOD)
    assert ai.ask("translate", TR, "translation")["translations"][0]["pages"][0]["text"] == "hi"


def test_json_in_code_fence_is_accepted(project, reply):
    reply["text"] = "```json\n" + json.dumps(GOOD) + "\n```"
    assert ai.ask("translate", TR, "translation")["translations"][0]["pages"][0]["page"] == 1


@pytest.mark.parametrize(
    "bad",
    [
        {"translation": []},  # missing field
        {"translations": "x"},  # wrong type
        {"translations": [{"language": "en", "pages": [{"page": "one", "text": "t"}]}]},  # wrong nested type
        {"translations": [{"language": "en", "pages": [{"page": 1}]}]},  # missing nested field
    ],
)
def test_invalid_json_rejected(project, reply, bad):
    reply["text"] = json.dumps(bad)
    with pytest.raises(jsonschema.ValidationError):
        ai.ask("translate", TR, "translation")


def test_synthesis_enum_enforced(project, reply):
    bad = {"is_zine": {"verdict": "maybe", "reason": ""}, "topics": [], "vibes": [],
           "origin": {"publisher": "", "collective": "", "city": "", "country": "", "year": "", "evidence": []},
           "original_language": "es", "description_en": "x", "about_en": "y", "description_original": "", "about_original": ""}
    reply["text"] = json.dumps(bad)
    inputs = {"metadata": {}, "batches": [], "text": "", "topics": [], "vibes": [], "original_language_hint": "Spanish"}
    with pytest.raises(jsonschema.ValidationError):
        ai.ask("synthesize", inputs, "synthesis")


def test_non_json_rejected(project, reply):
    reply["text"] = "Sure! Here is a summary."
    with pytest.raises(json.JSONDecodeError):
        ai.ask("translate", TR, "translation")


# --- retries ----------------------------------------------------------------

@pytest.fixture
def flaky(project, monkeypatch):
    write_config(project, provider="flaky", max_retries=3, base_delay=1.0, max_delay=3.0)
    sleeps: list[float] = []
    monkeypatch.setattr(ai, "_sleep", sleeps.append)
    state = {"fail": 0, "calls": 0}

    def provider(prompt, **kw):
        state["calls"] += 1
        if state["calls"] <= state["fail"]:
            raise RateLimitError("429")
        return "ok"

    monkeypatch.setitem(PROVIDERS, "flaky", provider)
    return state, sleeps


def test_retries_with_exponential_backoff(flaky):
    state, sleeps = flaky
    state["fail"] = 3
    assert ai.ask("hello", {"name": "x"}) == "ok"
    assert state["calls"] == 4
    assert sleeps == [1.0, 2.0, 3.0]  # doubles, capped at max_delay


def test_gives_up_after_max_retries(flaky):
    state, sleeps = flaky
    state["fail"] = 99
    with pytest.raises(RateLimitError):
        ai.ask("hello", {"name": "x"})
    assert state["calls"] == 4
    assert len(sleeps) == 3


def test_other_errors_are_not_retried(project, monkeypatch):
    calls = []

    def broken(prompt, **kw):
        calls.append(1)
        raise RuntimeError("bad request")

    monkeypatch.setitem(PROVIDERS, "broken", broken)
    monkeypatch.setenv("APP_PROVIDER", "broken")
    with pytest.raises(RuntimeError):
        ai.ask("hello", {"name": "x"})
    assert len(calls) == 1


def test_gemini_without_key_fails_fast(project, monkeypatch):
    monkeypatch.setenv("APP_PROVIDER", "gemini")
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        ai.ask("hello", {"name": "x"})
