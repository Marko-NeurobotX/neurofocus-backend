"""
Storage guarantees for every exercise, not only Stroop: a verified result is
stored once (a repeat is idempotent), and another user can neither read it,
list it nor overwrite it.
"""

import copy
import json
import uuid
from pathlib import Path

import pytest

from apps.exercises.models import ExerciseResult

pytestmark = pytest.mark.django_db
URL = "/api/v1/exercise-results/"
FIXTURES = Path(__file__).parent / "fixtures"
ONE = {f.name.removesuffix("_golden.json"): json.loads(f.read_text())["results"][0] for f in sorted(FIXTURES.glob("*_golden.json"))}


def test_all_twelve_exercises_have_fixtures():
    assert len(ONE) == 12


@pytest.mark.parametrize("exercise", sorted(ONE))
def test_stored_once_verified_and_private(auth, auth_other, user, exercise):
    p = copy.deepcopy(ONE[exercise])
    p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())

    first = auth.post(URL, p, format="json")
    assert first.status_code == 201, first.data
    assert first.data["validation"]["status"] == "verified"
    again = auth.post(URL, p, format="json")
    assert again.status_code == 200 and again.data["validation"] == first.data["validation"]
    assert ExerciseResult.objects.filter(pk=p["id"]).count() == 1

    assert auth_other.get(f"{URL}{p['id']}/").status_code == 404
    assert auth_other.get(URL).data["count"] == 0
    assert auth_other.post(URL, p, format="json").status_code == 409
    assert ExerciseResult.objects.get(pk=p["id"]).user == user  # the other user's attempt changed nothing
    assert auth.get(f"{URL}{p['id']}/").data["trials"][0]["index"] == 0


@pytest.mark.parametrize("exercise", sorted(ONE))
@pytest.mark.parametrize("params", [{}, {"trials": "many"}], ids=["empty", "wrong-type"])
def test_invalid_params_are_a_400_never_a_500(auth, exercise, params):
    p = copy.deepcopy(ONE[exercise])
    p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
    p["difficulty"]["params"] = params
    r = auth.post(URL, p, format="json")
    assert r.status_code == 400, r.data
    assert "difficulty.params" in json.dumps(r.data["error"]["fields"])


WEIRD = [None, "", "x", "1-x", -1, 10**9, 0.5, True, [], [1, "a"], {}, {"shape": 3}]


@pytest.mark.parametrize("exercise", sorted(ONE))
def test_malformed_trials_never_crash_the_server(auth, exercise):
    """Deterministic fuzzing: one odd value in one trial field must give 201 or 400, never a 500."""
    import random

    rand = random.Random(exercise)
    for _ in range(40):
        p = copy.deepcopy(ONE[exercise])
        p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
        t = rand.choice(p["trials"])
        data = t.get("stimulusData") or {}
        if data and rand.random() < 0.6:
            data[rand.choice(sorted(data))] = rand.choice(WEIRD)
        else:
            t[rand.choice(["response", "expected", "level", "condition", "stimulus", "rtMs", "block", "stimulusData"])] = rand.choice(WEIRD)
        r = auth.post(URL, p, format="json")
        assert r.status_code in (201, 400), (exercise, r.status_code, t)
