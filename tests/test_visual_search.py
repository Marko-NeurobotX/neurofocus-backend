import copy
import json
import uuid
from pathlib import Path

import pytest

from apps.exercises.models import ExerciseResult
from apps.exercises.scoring.visual_search import score

pytestmark = pytest.mark.django_db
URL = "/api/v1/exercise-results/"
GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "visual-search_golden.json").read_text())["results"]


def payload(level="beginner", pick=lambda r: True):
    r = next(r for r in GOLDEN if r["difficulty"]["level"] == level and pick(r))
    p = copy.deepcopy(r)
    p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
    return p


def fix_accuracy(p):
    p["accuracy"] = sum(t["correct"] for t in p["trials"]) / len(p["trials"])


def test_every_level_and_primary_metric_branch_is_verified(auth):
    picks = [
        ("beginner", lambda r: True),
        ("intermediate", lambda r: True),
        ("advanced", lambda r: True),
        ("adaptive", lambda r: r["primaryMetric"] == "rtPresent"),
        ("adaptive", lambda r: len({t["level"] for t in r["trials"]}) >= 3),
    ]
    for level, pick in picks:
        r = auth.post(URL, payload(level, pick), format="json")
        assert r.status_code == 201, r.data
        assert r.data["validation"]["status"] == "verified"
    assert ExerciseResult.objects.filter(exercise_id="visual-search", validation_status="verified").count() == 5


def _swap_present(p):
    """Turn an absent display into a present one: the design no longer balances."""
    t = next(t for t in p["trials"] if t["expected"] == "absent")
    t["stimulusData"]["present"] = True
    t["stimulus"] = t["stimulus"].replace(";absent", ";present")
    t["expected"] = "present"
    if t["response"] is not None:
        t["correct"] = t["response"] == "present"
        t["outcome"] = "correct" if t["correct"] else "incorrect"


@pytest.mark.parametrize(
    "level,mutate,needle",
    [
        ("beginner", _swap_present, "design"),
        ("beginner", lambda p: p["trials"][0].update(level=24), "level"),
        ("beginner", lambda p: p["trials"][0].update(expected="present" if p["trials"][0]["expected"] == "absent" else "absent"), "expected"),
        ("beginner", lambda p: p["trials"][0].update(condition="conjunction", stimulusData={**p["trials"][0]["stimulusData"], "condition": "conjunction"}), "design"),
        ("beginner", lambda p: p["trials"][0].update(response="maybe"), "response"),
        ("beginner", lambda p: p["trials"][0].update(rtMs=7000, anticipation=False), "deadline"),
        ("beginner", lambda p: p["difficulty"]["params"].update(setSizes="4"), "setSizes"),
        # Adaptive: claim a larger (harder) display than the rule allowed.
        ("adaptive", lambda p: [t.update(level=24, stimulusData={**t["stimulusData"], "setSize": 24}, stimulus=t["stimulus"].replace("n=8", "n=24")) for t in p["trials"][8:16]], "adaptive rule"),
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


def test_migrated_v2_results_read_set_size_from_the_label(auth):
    p = payload("intermediate")
    for t in p["trials"]:
        t["stimulusData"] = {"tag": t["stimulus"].split(";")[-1], "n": t["stimulusData"]["setSize"]}  # what parseLabel produces
    assert score(p["trials"])["metrics"] == p["metrics"]
    r = auth.post(URL, p, format="json")
    assert r.status_code == 201, r.data
    assert r.data["validation"]["status"] == "verified"


def test_wrong_primary_metric_is_a_mismatch(auth):
    p = payload("beginner")  # feature only, two set sizes → slopeFeature
    p["primaryMetric"] = "rtPresent"
    r = auth.post(URL, p, format="json")
    assert r.status_code == 201
    assert r.data["validation"]["status"] == "mismatch"
    assert any("primaryMetric" in n for n in r.data["validation"]["notes"])


def test_pattern_tones_are_accepted(auth):
    """Users who draw tones as patterns send options.tones = "pattern"; such results were once rejected."""
    p = payload("intermediate")
    p["difficulty"]["options"] = {"tones": "pattern"}
    p["configKey"] = p["configKey"].replace("|-", "|tones=pattern")
    r = auth.post(URL, p, format="json")
    assert r.status_code == 201, r.data
    assert r.data["validation"]["status"] == "verified"


@pytest.mark.parametrize("options", [{"tones": "neon"}, {"timed": True}])
def test_other_options_are_rejected(auth, options):
    p = payload("intermediate")
    p["difficulty"]["options"] = options
    r = auth.post(URL, p, format="json")
    assert r.status_code == 400 and "difficulty.options" in json.dumps(r.data["error"]["fields"])
