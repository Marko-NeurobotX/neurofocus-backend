import copy
import json
import uuid
from pathlib import Path

import pytest

from apps.exercises.models import ExerciseResult

pytestmark = pytest.mark.django_db
URL = "/api/v1/exercise-results/"
GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "flanker_golden.json").read_text())["results"]


def payload(level="beginner", pick=lambda r: True):
    r = next(r for r in GOLDEN if r["difficulty"]["level"] == level and pick(r))
    p = copy.deepcopy(r)
    p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
    return p


def moved(r):
    return len({t["level"] for t in r["trials"]}) > 1


def fix_accuracy(p):
    p["accuracy"] = sum(t["correct"] for t in p["trials"]) / len(p["trials"])


def test_flanker_is_verified(auth):
    for level in ("beginner", "intermediate", "advanced", "adaptive"):
        r = auth.post(URL, payload(level), format="json")
        assert r.status_code == 201, r.data
        assert r.data["validation"]["status"] == "verified"
    assert ExerciseResult.objects.filter(exercise_id="flanker", validation_status="verified").count() == 4


def test_adaptive_session_with_step_changes_is_verified(auth):
    r = auth.post(URL, payload("adaptive", moved), format="json")
    assert r.status_code == 201 and r.data["validation"]["status"] == "verified"
    assert r.data["metrics"]["finalStep"] >= 2


def _first_correct(p):
    return next(t for t in p["trials"] if t["correct"])


@pytest.mark.parametrize(
    "level,mutate,needle",
    [
        ("beginner", lambda p: p["trials"][0].update(expected="up"), "expected"),
        ("beginner", lambda p: p["trials"][0]["stimulusData"].update(target="up"), "target"),
        ("beginner", lambda p: p["trials"][0]["stimulusData"].update(condition="neutral" if p["trials"][0]["condition"] != "neutral" else "congruent"), "stimulusData.condition"),
        ("beginner", lambda p: p["trials"][0]["stimulusData"].update(spacingEm=0.1), "spacingEm"),
        ("beginner", lambda p: p["trials"][0]["stimulusData"].update(items=7), "items"),
        ("beginner", lambda p: p["trials"][0].update(level=2), "level"),
        ("beginner", lambda p: _first_correct(p).update(correct=False), "correct"),
        ("beginner", lambda p: p["trials"][0].update(response="space", correct=False, outcome="incorrect"), "response"),
        ("beginner", lambda p: p["difficulty"]["options"].update(timed=True), "options"),
        ("beginner", lambda p: p["difficulty"]["params"].update(spacingEm=0.7), "difficulty.params.spacingEm"),
        # Claiming a closer spacing than the adaptive rule allows.
        ("adaptive", lambda p: [t.update(level=4, stimulusData={**t["stimulusData"], "spacingEm": 0.1}) for t in p["trials"][15:30]], "adaptive rule"),
        ("adaptive", lambda p: p["trials"][20].update(block=0), "block"),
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


def test_stroop_style_interference_is_a_mismatch(auth):
    """Flanker interference is incongruent − congruent; a client using neutral would be flagged, not trusted."""
    p = payload("intermediate")
    m = p["metrics"]
    correct = m["interference"]
    m["interference"] = m["rtIncongruent"] - m["rtNeutral"]
    assert m["interference"] != correct  # the fixture's neutral and congruent RTs differ
    r = auth.post(URL, p, format="json")
    assert r.status_code == 201
    assert r.data["validation"]["status"] == "mismatch"
    assert any("interference" in n for n in r.data["validation"]["notes"])
