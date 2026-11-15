"""Rule Shift (card sorting with unannounced rule changes) through the API and its rules."""

import copy
import json
import uuid
from pathlib import Path

import pytest

from apps.exercises.models import ExerciseResult
from apps.exercises.scoring.rule_shift import fields, rule_state, score

pytestmark = pytest.mark.django_db
URL = "/api/v1/exercise-results/"
GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "rule-shift_golden.json").read_text())["results"]
PARAMS = {"dims": 3, "criterion": 3, "maxTrials": 20, "maxCategories": 5}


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
    assert len(configs) == 6  # 3 levels × (colours, patterns)


def test_fixtures_cover_rule_changes_errors_and_both_endings():
    m = [r["metrics"] for r in GOLDEN]
    assert any(x["categories"] == 0 and x["trialsToFirstCategory"] == 0 for x in m)  # never completed a rule
    assert any(x["perseverativeErrors"] > 0 for x in m) and any(x["otherErrors"] > 0 for x in m)
    assert any(x["failureToMaintainSet"] > 0 for x in m)
    assert any(r["metrics"]["categories"] == r["difficulty"]["params"]["maxCategories"] for r in GOLDEN)
    assert any(len(r["trials"]) == r["difficulty"]["params"]["maxTrials"] for r in GOLDEN)
    # The beginner level uses two rules only.
    assert {t["stimulusData"]["rule"] for r in GOLDEN if r["difficulty"]["level"] == "beginner" for t in r["trials"]} <= {"color", "shape"}


def _first_after_shift(p):
    return next(t for t in p["trials"] if t["condition"] == "after-shift")


def _claim_old_rule(p):
    """Keep sorting by the first rule after it changed: the server knows the rule changed."""
    t = _first_after_shift(p)
    f = fields(t)
    t["stimulusData"]["rule"] = f["prev"]
    t["expected"] = f[f["prev"]]


def _duplicate_pointer(p):
    t = p["trials"][0]
    t["stimulusData"]["shape"] = t["stimulusData"]["color"]


@pytest.mark.parametrize(
    "level,mutate,needle",
    [
        ("intermediate", _claim_old_rule, "the earlier answers give rule"),
        ("intermediate", _duplicate_pointer, "three different reference cards"),
        ("intermediate", lambda p: p["trials"][0].update(expected=str((int(p["trials"][0]["expected"]) + 1) % 4)), "sorting by"),
        ("intermediate", lambda p: p["trials"][0].update(response=None, rtMs=None, outcome="timeout", correct=False), "every recorded trial has a response"),
        ("intermediate", lambda p: p["trials"].pop(), "the session continues"),
        ("beginner", lambda p: p["difficulty"]["params"].update(criterion=3), "criterion"),
        ("advanced", lambda p: p["difficulty"]["options"].update(timed=True), "options"),
        ("intermediate", lambda p: p["trials"][1].update(block=4), "block"),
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


def test_an_extra_card_after_the_last_rule_is_rejected(auth):
    r = next(r for r in GOLDEN if r["metrics"]["categories"] == r["difficulty"]["params"]["maxCategories"])
    p = payload(r["difficulty"]["level"], lambda x: x is r)
    p["trials"].append({**p["trials"][-1], "index": len(p["trials"])})
    fix_accuracy(p)
    r = auth.post(URL, p, format="json")
    assert r.status_code == 400 and "already ended" in json.dumps(r.data["error"]["fields"])


def test_tampered_perseveration_is_a_mismatch(auth):
    p = payload("intermediate")
    p["metrics"]["perseverativeErrors"] += 1
    p["metrics"]["otherErrors"] -= 1
    r = auth.post(URL, p, format="json")
    assert r.status_code == 201 and r.data["validation"]["status"] == "mismatch"


def card(rule, prev, response, correct, color=0, shape=1, count=2):
    return {
        "correct": correct,
        "response": response,
        "stimulusData": {"color": color, "shape": shape, "count": count, "rule": rule, "prev": prev},
        "stimulus": "",
    }


def test_rule_replay_cycles_through_the_dimensions():
    hist = [{"correct": True}] * 3
    assert rule_state([], PARAMS) == {"rule": "color", "prev": None, "categories": 0}
    assert rule_state(hist, PARAMS) == {"rule": "shape", "prev": "color", "categories": 1}
    assert rule_state(hist * 3, PARAMS)["rule"] == "color"  # after count comes colour again
    assert rule_state([{"correct": True}, {"correct": True}, {"correct": False}], PARAMS)["categories"] == 0  # the run restarts


def test_error_types():
    recs = (
        [card("color", None, "0", True)] * 3  # first rule done
        + [card("shape", "color", "0", False)]  # answered by the old rule (colour → card 0): perseverative
        + [card("shape", "color", "3", False)]  # neither rule: other error
        + [card("shape", "color", "1", True)] * 3  # second rule done
    )
    m = score(recs, PARAMS)["metrics"]
    assert (m["categories"], m["perseverativeErrors"], m["otherErrors"], m["trialsToFirstCategory"]) == (2, 1, 1, 3)


def test_failure_to_maintain_set_needs_five_correct_in_a_row():
    params = {**PARAMS, "criterion": 8}
    m = score([card("color", None, "0", True)] * 5 + [card("color", None, "3", False)], params)["metrics"]
    assert m["failureToMaintainSet"] == 1
    m = score([card("color", None, "0", True)] * 4 + [card("color", None, "3", False)], params)["metrics"]
    assert m["failureToMaintainSet"] == 0


def test_schema_2_labels_are_still_scored():
    legacy = {"correct": False, "response": "0", "stimulus": "color=0;shape=1;count=2;rule=shape;prev=color"}
    assert score([legacy], PARAMS)["metrics"]["perseverativeErrors"] == 1
