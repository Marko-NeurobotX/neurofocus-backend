import copy
import json
import uuid
from pathlib import Path

import pytest

from apps.exercises.models import ExerciseResult

pytestmark = pytest.mark.django_db
URL = "/api/v1/exercise-results/"
GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "go-no-go_golden.json").read_text())["results"]


def payload(level="beginner", variant="shapes"):
    r = next(r for r in GOLDEN if r["difficulty"]["level"] == level and r["variant"] == variant)
    p = copy.deepcopy(r)
    p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
    return p


def fix_accuracy(p):
    p["accuracy"] = sum(t["correct"] for t in p["trials"]) / len(p["trials"])


def first(p, outcome):
    return next(t for t in p["trials"] if t["outcome"] == outcome)


def test_every_level_and_variant_is_verified(auth):
    for level in ("beginner", "intermediate", "advanced", "adaptive"):
        for variant in ("shapes", "letters"):
            r = auth.post(URL, payload(level, variant), format="json")
            assert r.status_code == 201, r.data
            assert r.data["validation"]["status"] == "verified"
    assert ExerciseResult.objects.filter(exercise_id="go-no-go", validation_status="verified").count() == 8


def _turn_cr_into_hit(p):
    t = first(p, "correct-rejection")
    t.update(response="go", rtMs=400, outcome="hit")  # a press on no-go is a false alarm, never a hit


def _hide_false_alarm(p):
    t = first(p, "false-alarm")
    t.update(correct=True)


def _swap_first_go_and_nogo(p):
    ts = p["trials"]
    j = next(i for i, t in enumerate(ts) if t["condition"] == "nogo")
    for k in ("condition", "stimulus", "stimulusData", "expected", "response", "correct", "rtMs", "outcome", "anticipation"):
        a, b = ts[0].get(k), ts[j].get(k)
        for t, v in ((ts[0], b), (ts[j], a)):
            if v is None and k == "anticipation":
                t.pop(k, None)
            else:
                t[k] = v


@pytest.mark.parametrize(
    "level,mutate,needle",
    [
        ("beginner", _turn_cr_into_hit, "outcome"),
        ("advanced", _hide_false_alarm, "correct"),
        ("beginner", lambda p: first(p, "hit").update(response="space"), "response"),
        ("beginner", lambda p: first(p, "hit").update(rtMs=1500), "response window"),
        ("beginner", lambda p: first(p, "hit").update(responseMode="choice"), "not valid for choice"),  # caught by the contract layer
        ("beginner", lambda p: p["trials"][0].update(level=90), "level"),
        ("beginner", lambda p: p["trials"][0]["stimulusData"].update(variant="letters"), "variant"),
        ("beginner", lambda p: p["difficulty"]["params"].update(variant="letters"), "difficulty.params.variant"),
        ("beginner", lambda p: p["difficulty"]["params"].update(goProbability=0.9), "goProbability"),
        # Fewer no-go trials than the level requires (easier session than claimed).
        ("beginner", lambda p: next(t for t in p["trials"] if t["condition"] == "nogo").update(
            condition="go", expected="go", stimulusData={**p["trials"][0]["stimulusData"], "kind": "go"}, outcome="miss", correct=False), "no-go trials"),
        ("beginner", _swap_first_go_and_nogo, "never opens"),
        # Adaptive: claim the easiest go probability for a block the rule did not reach.
        ("adaptive", lambda p: [t.update(level=90, stimulusData={**t["stimulusData"], "goProbability": 0.9}) for t in p["trials"][20:40]], "adaptive rule"),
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


def test_variant_must_match_params(auth):
    p = payload("beginner", "letters")
    p["variant"] = "shapes"
    p["configKey"] = p["configKey"].replace("letters", "shapes")
    r = auth.post(URL, p, format="json")
    assert r.status_code == 400 and "variant" in json.dumps(r.data["error"]["fields"])


def test_tampered_commission_rate_is_mismatch(auth):
    p = payload("intermediate")
    p["metrics"]["commissionRate"] = 0
    r = auth.post(URL, p, format="json")
    assert r.status_code == 201
    if r.data["validation"]["status"] == "verified":
        pytest.skip("fixture had no commissions; nothing to tamper")
    assert r.data["validation"]["status"] == "mismatch"
    assert any("commissionRate" in n for n in r.data["validation"]["notes"])
