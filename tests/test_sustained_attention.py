import copy
import json
import uuid
from pathlib import Path

import pytest

from apps.exercises.models import ExerciseResult

pytestmark = pytest.mark.django_db
URL = "/api/v1/exercise-results/"
GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "sustained-attention_golden.json").read_text())["results"]


def payload(level="beginner", pick=lambda r: True):
    r = next(r for r in GOLDEN if r["difficulty"]["level"] == level and pick(r))
    p = copy.deepcopy(r)
    p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
    return p


def fix_accuracy(p):
    p["accuracy"] = sum(t["correct"] for t in p["trials"]) / len(p["trials"])


def test_every_level_is_verified(auth):
    for level in ("beginner", "intermediate", "advanced"):
        r = auth.post(URL, payload(level), format="json")
        assert r.status_code == 201, r.data
        assert r.data["validation"]["status"] == "verified"
    r = auth.post(URL, payload("advanced", lambda r: "preErrorRt" in r["metrics"]), format="json")
    assert r.status_code == 201 and r.data["validation"]["status"] == "verified"
    assert ExerciseResult.objects.filter(exercise_id="sustained-attention", validation_status="verified").count() == 4


def test_adaptive_level_does_not_exist(auth):
    p = payload("beginner")
    p["difficulty"]["level"] = "adaptive"
    p["configKey"] = "sustained-attention|default|adaptive|-"
    r = auth.post(URL, p, format="json")
    assert r.status_code == 400  # rejected by the catalogue: SART has no adaptive level


def _first(p, outcome):
    return next(t for t in p["trials"] if t["outcome"] == outcome)


def _replace_digit(t, digit):
    t["stimulusData"]["digit"] = digit
    t["stimulus"] = f"digit={digit}"


def _drop_a_three(p):
    """Turn one no-go 3 into a go digit: fewer chances to fail than the procedure requires."""
    t = next(t for t in p["trials"] if t["condition"] == "nogo")
    _replace_digit(t, 9)
    t.update(condition="go", expected="go", response="go", rtMs=400, correct=True, outcome="hit")
    t.pop("anticipation", None)


@pytest.mark.parametrize(
    "mutate,needle",
    [
        (lambda p: _first(p, "false-alarm" if any(t["outcome"] == "false-alarm" for t in p["trials"]) else "correct-rejection").update(outcome="hit"), "outcome"),
        (lambda p: _first(p, "hit").update(condition="nogo"), "condition"),
        (lambda p: _first(p, "hit")["stimulusData"].update(scale=3), "scale"),
        (lambda p: _first(p, "hit").update(rtMs=1700, anticipation=False), "response window"),  # window 1300 ms + 250 ms tolerance
        (lambda p: _first(p, "hit").update(level=1), "no level"),
        (_drop_a_three, "every digit 1–9 once"),
        (lambda p: p["difficulty"]["params"].update(maskMs=1500), "difficulty.params.maskMs"),
        (lambda p: p["trials"].pop(), "expected 54 trials"),
    ],
)
def test_contradictions_are_rejected(auth, mutate, needle):
    p = payload("beginner")
    mutate(p)
    fix_accuracy(p)
    r = auth.post(URL, p, format="json")
    assert r.status_code == 400, r.data
    assert needle in json.dumps(r.data["error"]["fields"], ensure_ascii=False)
    assert ExerciseResult.objects.count() == 0


def test_dropping_conditional_metrics_is_a_mismatch(auth):
    p = payload("advanced", lambda r: "preErrorRt" in r["metrics"])
    del p["metrics"]["preErrorRt"]
    r = auth.post(URL, p, format="json")
    assert r.status_code == 201
    assert r.data["validation"]["status"] == "mismatch"
    assert any("preErrorRt" in n for n in r.data["validation"]["notes"])
