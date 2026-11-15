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
