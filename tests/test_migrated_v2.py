"""
Results recorded before schema 3 and migrated on the device are uploaded with
"Prenesi na nalog". The fixtures are produced by the frontend's own
migrateResultV2toV3(); they must be accepted and verified like new results.
"""

import copy
import json
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.django_db
URL = "/api/v1/exercise-results/"
FIXTURES = Path(__file__).parent / "fixtures"
CASES = [(f.name.removesuffix("_from_v2.json"), r) for f in sorted(FIXTURES.glob("*_from_v2.json")) for r in json.loads(f.read_text())["results"]]


def test_fixtures_exist_for_the_exercises_ported_after_schema_3():
    assert {ex for ex, _ in CASES} == {"memory-grid", "sequence-recall", "symbol-matching", "rule-shift", "pattern-recognition"}


@pytest.mark.parametrize("exercise,r", CASES, ids=[r["configKey"] for _, r in CASES])
def test_migrated_result_is_accepted_and_verified(auth, exercise, r):
    p = copy.deepcopy(r)
    p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
    res = auth.post(URL, p, format="json")
    assert res.status_code == 201, res.data
    assert res.data["validation"]["status"] == "verified", res.data["validation"]
