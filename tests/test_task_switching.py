import copy
import json
import uuid
from pathlib import Path

import pytest

from apps.exercises.models import ExerciseResult
from apps.exercises.scoring.task_switching import score

pytestmark = pytest.mark.django_db
URL = "/api/v1/exercise-results/"
GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "task-switching_golden.json").read_text())["results"]


def payload(level="beginner", pick=lambda r: True):
    r = next(r for r in GOLDEN if r["difficulty"]["level"] == level and pick(r))
    p = copy.deepcopy(r)
    p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
    return p


def fix_accuracy(p):
    p["accuracy"] = sum(t["correct"] for t in p["trials"]) / len(p["trials"])


def test_every_level_is_verified(auth):
    for level in ("beginner", "intermediate", "advanced", "adaptive"):
        r = auth.post(URL, payload(level), format="json")
        assert r.status_code == 201, r.data
        assert r.data["validation"]["status"] == "verified"
    stepped = payload("adaptive", lambda r: len({t["level"] for t in r["trials"]}) > 2)
    r = auth.post(URL, stepped, format="json")
    assert r.status_code == 201 and r.data["validation"]["status"] == "verified"
    assert ExerciseResult.objects.filter(exercise_id="task-switching", validation_status="verified").count() == 5


def _flip_task(t):
    t["stimulusData"]["task"] = "magnitude" if t["stimulusData"]["task"] == "parity" else "parity"


def _relabel_switch_as_repeat(p):
    t = next(t for t in p["trials"] if t["condition"] == "switch")
    t["condition"] = "repeat"


@pytest.mark.parametrize(
    "level,mutate,needle",
    [
        ("intermediate", _relabel_switch_as_repeat, "condition"),
        ("intermediate", lambda p: p["trials"][1].update(condition="first"), "condition"),
        ("beginner", lambda p: _flip_task(p["trials"][0]), "AABB"),
        ("intermediate", lambda p: p["trials"][5]["stimulusData"].update(digit=5), "digit"),
        ("intermediate", lambda p: p["trials"][5].update(expected="left" if p["trials"][5]["expected"] == "right" else "right"), "expected"),
        ("intermediate", lambda p: p["trials"][5]["stimulusData"].update(congruent=not p["trials"][5]["stimulusData"]["congruent"]), "congruent"),
        ("intermediate", lambda p: p["trials"][5]["stimulusData"].update(csiMs=800), "csiMs"),
        ("intermediate", lambda p: p["trials"][5].update(rtMs=3500, anticipation=False), "deadline"),
        ("intermediate", lambda p: p["difficulty"]["params"].update(csiMs=800), "difficulty.params.csiMs"),
        ("beginner", lambda p: p["trials"].pop(), "expected 32 trials"),
        # Claiming a shorter (harder) cue interval than the adaptive rule allows.
        ("adaptive", lambda p: [t.update(level=100, stimulusData={**t["stimulusData"], "csiMs": 100}) for t in p["trials"][16:32]], "adaptive rule"),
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


def test_migrated_v2_results_without_congruent_flag(auth):
    """Schema-v2 labels carried congruency as a bare ';congruent' tag; parseLabel stores it as `tag`."""
    p = payload("intermediate")
    for t in p["trials"]:
        cong = t["stimulusData"].pop("congruent")
        if cong:
            t["stimulusData"]["tag"] = "congruent"
    assert score(p["trials"])["metrics"] == p["metrics"]
    r = auth.post(URL, p, format="json")
    assert r.status_code == 201, r.data
    assert r.data["validation"]["status"] == "verified"


def test_tampered_switch_cost_is_mismatch(auth):
    p = payload("advanced")
    p["metrics"]["switchCost"] += 50
    r = auth.post(URL, p, format="json")
    assert r.status_code == 201
    assert r.data["validation"]["status"] == "mismatch"
    assert any("switchCost" in n for n in r.data["validation"]["notes"])
