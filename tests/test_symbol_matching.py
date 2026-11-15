"""Symbol Matching (60 s same/different) through the API and its rules."""

import copy
import json
import uuid
from pathlib import Path

import pytest

from apps.exercises.models import ExerciseResult
from apps.exercises.scoring.symbol_matching import adaptive_length, score

pytestmark = pytest.mark.django_db
URL = "/api/v1/exercise-results/"
GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "symbol-matching_golden.json").read_text())["results"]


def payload(level="intermediate", pick=lambda r: True):
    r = next(r for r in GOLDEN if r["difficulty"]["level"] == level and pick(r))
    p = copy.deepcopy(r)
    p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
    return p


def fix_accuracy(p):
    p["accuracy"] = sum(t["correct"] for t in p["trials"]) / len(p["trials"])


def first(p, condition):
    return next(t for t in p["trials"] if t["condition"] == condition)


def test_every_configuration_is_verified(auth):
    configs = {r["configKey"]: r for r in GOLDEN}
    for key, r in configs.items():
        p = copy.deepcopy(r)
        p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
        res = auth.post(URL, p, format="json")
        assert res.status_code == 201, (key, res.data)
        assert res.data["validation"]["status"] == "verified", (key, res.data["validation"])
    assert len(configs) == 12  # 4 levels × (default, shape only, patterns)


def test_fixtures_cover_every_kind_of_difference_and_both_adaptive_directions():
    conditions = {t["condition"] for r in GOLDEN for t in r["trials"]}
    assert conditions == {"same", "diff-shape", "diff-tone", "diff-order"}
    assert not any(t["condition"] == "diff-tone" for r in GOLDEN if r["difficulty"]["options"].get("shapeOnly") for t in r["trials"])
    moves = set()
    for r in GOLDEN:
        if r["difficulty"]["level"] == "adaptive":
            lengths = [r["trials"][i]["level"] for i in range(0, len(r["trials"]), 10)]
            moves |= {(b > a) - (b < a) for a, b in zip(lengths, lengths[1:])}
    assert moves == {-1, 0, 1}
    assert all(t["response"] is not None for r in GOLDEN for t in r["trials"])


def _tone_in_shape_only(p):
    t = first(p, "diff-shape")
    i = next(k for k, (a, b) in enumerate(zip(t["stimulusData"]["left"], t["stimulusData"]["right"])) if a != b)
    t["stimulusData"]["right"][i] = {**t["stimulusData"]["left"][i], "tone": (t["stimulusData"]["left"][i]["tone"] + 1) % 4}
    t["stimulusData"]["diff"] = "tone"
    t["condition"] = "diff-tone"


def _same_pair_that_differs(p):
    t = first(p, "same")
    t["stimulusData"]["right"][0] = {**t["stimulusData"]["right"][0], "shape": "ring" if t["stimulusData"]["right"][0]["shape"] != "ring" else "star"}


def _slow_answers(p):
    for t in p["trials"]:
        if t["rtMs"] is not None:
            t["rtMs"] = 4000


@pytest.mark.parametrize(
    "level,pick,mutate,needle",
    [
        ("intermediate", lambda r: True, _same_pair_that_differs, "identical"),
        ("intermediate", lambda r: True, lambda p: first(p, "same").update(expected="different"), "expected"),
        ("intermediate", lambda r: True, lambda p: first(p, "same").update(response=None, rtMs=None, outcome="timeout", correct=False), "every recorded trial has a response"),
        ("intermediate", lambda r: r["difficulty"]["options"].get("shapeOnly"), _tone_in_shape_only, "not used at this level"),
        ("beginner", lambda r: True, lambda p: p["trials"][0].update(level=2), "string length"),
        ("adaptive", lambda r: True, lambda p: p["trials"][12].update(level=4), "string length"),
        ("intermediate", lambda r: True, _slow_answers, "after the 60 s limit"),
        ("intermediate", lambda r: True, lambda p: p["difficulty"]["params"].update(seconds=120), "seconds"),
        ("intermediate", lambda r: True, lambda p: p["difficulty"]["options"].update(shapeOnly="yes"), "shapeOnly"),
    ],
)
def test_contradictions_are_rejected(auth, level, pick, mutate, needle):
    p = payload(level, pick)
    mutate(p)
    fix_accuracy(p)
    r = auth.post(URL, p, format="json")
    assert r.status_code == 400, r.data
    assert needle in json.dumps(r.data["error"]["fields"], ensure_ascii=False)
    assert ExerciseResult.objects.count() == 0


def test_tampered_rate_is_a_mismatch(auth):
    p = payload()
    p["metrics"]["correctPerMinute"] += 5
    r = auth.post(URL, p, format="json")
    assert r.status_code == 201 and r.data["validation"]["status"] == "mismatch"


def test_adaptive_length_rule():
    block = lambda n_correct: [{"correct": i < n_correct} for i in range(10)]  # noqa: E731
    assert adaptive_length([], 1) == 1
    assert adaptive_length(block(9), 1) == 2  # 90 % → longer
    assert adaptive_length(block(9) + block(8), 1) == 2  # 80 % → stay
    assert adaptive_length(block(9) + block(7), 1) == 1  # 70 % → shorter
    assert adaptive_length(block(10) * 6, 1) == 4  # at most 4 glyphs
    assert adaptive_length(block(0) * 3, 1) == 1  # at least 1


def test_rate_is_per_minute_of_the_fixed_session_and_errors_by_kind():
    recs = [
        {"condition": "same", "correct": True, "rtMs": 700, "response": "same", "level": 2},
        {"condition": "same", "correct": False, "rtMs": 650, "response": "different", "level": 2},
        {"condition": "diff-tone", "correct": False, "rtMs": 900, "response": "same", "level": 3},
        {"condition": "diff-order", "correct": True, "rtMs": 800, "response": "different", "level": 3},
    ]
    m = score(recs, {"seconds": 60})["metrics"]
    assert (m["correct"], m["correctPerMinute"], m["errors"]) == (2, 2.0, 2)
    assert (m["falseDifferent"], m["errorsTone"], m["errorsShape"], m["errorsOrder"]) == (1, 1, 0, 0)
    assert (m["medianRt"], m["maxLength"]) == (750, 3)
