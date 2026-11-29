import importlib.util
import json

from conftest import REPO

spec = importlib.util.spec_from_file_location("run_eval", REPO / "evals" / "run_eval.py")
run_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_eval)

TR = {"source_language": "Spanish", "target_language": "English", "title": "t", "part": 1, "parts": 1,
      "pages": [], "description": "", "about": ""}


def test_score_one():
    assert run_eval.score_one({"about": "a", "x": 1}, {"about": "a"})
    assert not run_eval.score_one({"about": "b"}, {"about": "a"})
    assert run_eval.score_one("hi", {"text": "hi"})


def test_eval_runner_scores_examples(project, tmp_path):
    examples = tmp_path / "ex.jsonl"
    rows = [
        {"prompt": "translate", "schema": "translation", "inputs": TR, "expected": {"description": "A photocopied punk fanzine from Rosario."}},
        {"prompt": "translate", "schema": "translation", "inputs": TR, "expected": {"description": "nope"}},
        {"prompt": "missing_prompt", "inputs": {}, "expected": {"text": "x"}},
    ]
    examples.write_text("\n".join(json.dumps(r) for r in rows))
    report = run_eval.run(examples)
    assert (report["passed"], report["total"]) == (1, 3)
    assert run_eval.main([str(examples), "--min-score", "0.5"]) == 1
    assert run_eval.main([str(examples)]) == 0
