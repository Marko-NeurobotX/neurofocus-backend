"""Pattern Recognition (matrix items) through the API and its rules."""

import copy
import json
import uuid
from pathlib import Path

import pytest

from apps.exercises.models import ExerciseResult
from apps.exercises.scoring.pattern_recognition import adaptive_rules, score

pytestmark = pytest.mark.django_db
URL = "/api/v1/exercise-results/"
GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "pattern-recognition_golden.json").read_text())["results"]


def payload(level="intermediate", pick=lambda r: True):
    r = next(r for r in GOLDEN if r["difficulty"]["level"] == level and pick(r))
    p = copy.deepcopy(r)
    p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
    return p


def fix_accuracy(p):
    p["accuracy"] = sum(t["correct"] for t in p["trials"]) / len(p["trials"])


def test_every_configuration_is_verified(auth):
    configs = {r["configKey"]: r for r in GOLDEN}
    for key, r in configs.items():
        p = copy.deepcopy(r)
        p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
        res = auth.post(URL, p, format="json")
        assert res.status_code == 201, (key, res.data)
        assert res.data["validation"]["status"] == "verified", (key, res.data["validation"])
    assert len(configs) == 8


def test_fixtures_cover_timeouts_conditional_accuracies_and_adaptation():
    assert any(r["metrics"]["timeouts"] > 0 for r in GOLDEN)
    assert any("acc1" in r["metrics"] and "acc3" not in r["metrics"] for r in GOLDEN)  # keys only for rule counts that occurred
    assert any({"acc1", "acc2", "acc3"} <= set(r["metrics"]) for r in GOLDEN if r["difficulty"]["level"] == "adaptive")


def _answer_out_of_range(p):
    t = p["trials"][0]
    t["stimulusData"]["answerIndex"] = 6
    t["expected"] = "6"


def _two_rules_on_one_attribute(p):
    t = p["trials"][0]
    t["stimulusData"]["rules"] = [{"attr": "shape", "rule": "row"}, {"attr": "shape", "rule": "column"}]


@pytest.mark.parametrize(
    "level,mutate,needle",
    [
        ("intermediate", _answer_out_of_range, "answerIndex"),
        ("intermediate", _two_rules_on_one_attribute, "different attributes"),
        ("intermediate", lambda p: p["trials"][0].update(expected="5" if p["trials"][0]["expected"] != "5" else "4"), "answer index"),
        ("intermediate", lambda p: p["trials"].pop(), "expected 10 items"),
        ("beginner", lambda p: p["trials"][0].update(level=2, condition="rules-2"), "1 rule"),
        ("adaptive", lambda p: p["trials"][0].update(level=3, condition="rules-3"), "adaptive rule"),
        ("beginner", lambda p: p["trials"][0].update(response="5", correct=False, outcome="incorrect", rtMs=900), "response"),
        ("advanced", lambda p: p["difficulty"]["params"].update(options=4), "options"),
    ],
)
def test_contradictions_are_rejected(auth, level, mutate, needle):
    p = payload(level)
    mutate(p)
    fix_accuracy(p)
    r = auth.post(URL, p, format="json")
    assert r.status_code == 400, r.data
    assert needle in json.dumps(r.data["error"]["fields"], ensure_ascii=False)
    assert ExerciseResult.objects.count() == 0


def test_tampered_accuracy_by_rule_count_is_a_mismatch(auth):
    p = payload("adaptive", lambda r: "acc2" in r["metrics"])
    p["metrics"]["acc2"] = 1.0 if p["metrics"]["acc2"] != 1.0 else 0.5
    r = auth.post(URL, p, format="json")
    assert r.status_code == 201 and r.data["validation"]["status"] == "mismatch"


def test_adaptive_rule_count():
    c, w = {"correct": True}, {"correct": False}
    assert adaptive_rules([]) == 1
    assert adaptive_rules([c]) == 1
    assert adaptive_rules([c, c]) == 2  # two in a row → one more rule
    assert adaptive_rules([c, c, w]) == 1  # an error → one fewer
    assert adaptive_rules([c, c] * 5) == 3  # at most 3
    assert adaptive_rules([w, w]) == 1  # at least 1


def test_timeouts_and_accuracy_per_rule_count():
    recs = [
        {"level": 1, "correct": True, "response": "0", "rtMs": 4000},
        {"level": 2, "correct": False, "response": None, "rtMs": None},  # timeout
        {"level": 2, "correct": True, "response": "3", "rtMs": 9000},
    ]
    out = score(recs)
    m = out["metrics"]
    assert (m["itemsCorrect"], m["timeouts"], m["acc1"], m["acc2"]) == (2, 1, 1, 0.5)
    assert "acc3" not in m and m["medianSolveMs"] == 6500 == out["medianRtMs"]
