import copy
import json
import uuid
from pathlib import Path

import pytest

from apps.exercises.models import ExerciseResult

pytestmark = pytest.mark.django_db
URL = "/api/v1/exercise-results/"
GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "n-back_golden.json").read_text())["results"]


def payload(level="intermediate", variant="position", pick=lambda r: True):
    r = next(r for r in GOLDEN if r["difficulty"]["level"] == level and r["variant"] == variant and pick(r))
    p = copy.deepcopy(r)
    p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
    return p


def fix_accuracy(p):
    scored = [t for t in p["trials"] if t["scored"]]
    p["accuracy"] = sum(t["correct"] for t in scored) / len(scored)


def test_every_level_and_variant_is_verified(auth):
    for level in ("beginner", "intermediate", "advanced", "adaptive"):
        for variant in ("position", "symbol"):
            r = auth.post(URL, payload(level, variant), format="json")
            assert r.status_code == 201, r.data
            assert r.data["validation"]["status"] == "verified"
    assert ExerciseResult.objects.filter(exercise_id="n-back", validation_status="verified").count() == 8


def _first(p, cond):
    return next(t for t in p["trials"] if t["condition"] == cond)


def _break_target(p):
    """A 'target' whose item does not repeat the item from n back."""
    ts = p["trials"]
    i = next(i for i, t in enumerate(ts) if t["condition"] == "target")
    ts[i]["stimulusData"]["item"] = (ts[i - 2]["stimulusData"]["item"] + 1) % 9


def _score_warmup(p):
    _first(p, "filler")["scored"] = True


def _drop_a_target(p):
    """Relabel a target as a non-target: 5 targets left, an easier block than claimed."""
    t = _first(p, "target")
    t.update(condition="nontarget", expected=None)
    t["stimulusData"]["target"] = False


@pytest.mark.parametrize(
    "level,mutate,needle",
    [
        ("intermediate", _break_target, "repeats the item"),
        ("intermediate", _score_warmup, "warm-up"),
        ("intermediate", _drop_a_target, "item"),
        ("intermediate", lambda p: _first(p, "nontarget")["stimulusData"].update(item=12), "item"),
        ("intermediate", lambda p: _first(p, "nontarget").update(level=3), "n = 2"),
        ("intermediate", lambda p: _first(p, "nontarget").update(response="space", rtMs=500, correct=False, outcome="false-alarm"), "response"),
        ("intermediate", lambda p: p["trials"].pop(), "block 1"),
        ("intermediate", lambda p: p["difficulty"]["params"].update(soaMs=3000), "difficulty.params.soaMs"),
        # Adaptive: pretend block 1 ran at n = 3 although block 0's errors only allow n = 1 or 2.
        ("adaptive", lambda p: [t.update(level=3, stimulusData={**t["stimulusData"], "n": 3}) for t in p["trials"] if t["block"] == 1], "n = "),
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


def test_tampered_mean_n_is_a_mismatch(auth):
    p = payload("adaptive", pick=lambda r: r["primaryMetric"] == "meanN")
    p["metrics"]["meanN"] = 4
    r = auth.post(URL, p, format="json")
    assert r.status_code == 201
    assert r.data["validation"]["status"] == "mismatch"
    assert any("meanN" in n for n in r.data["validation"]["notes"])
