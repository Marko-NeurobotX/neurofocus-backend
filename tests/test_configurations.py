"""
Contract with the training screen: every configuration it can submit (exported
by the frontend, defaults and the pattern-tones preference included) must pass
the server's parameter checks. A gap here rejects real results with 400, as
happened once for Visual Search with tones = "pattern".
"""

import json
from pathlib import Path

import pytest

from apps.exercises.models import ExerciseDefinition
from apps.exercises.scoring import SCORERS

ROWS = json.loads((Path(__file__).parent / "fixtures" / "configurations.json").read_text())["configurations"]


def test_every_exercise_is_covered():
    assert {r["exerciseId"] for r in ROWS} == {ex for ex, _ in SCORERS}


@pytest.mark.parametrize("c", ROWS, ids=[r["configKey"] for r in ROWS])
def test_server_accepts_the_configuration(c):
    scorer = SCORERS[(c["exerciseId"], c["taskVersion"])]
    assert scorer.check_params(c["level"], c["params"], c["options"], c.get("variant")) == []


@pytest.mark.django_db
def test_catalogue_knows_every_level_and_variant():
    defs = {d.id: d for d in ExerciseDefinition.objects.all()}
    for c in ROWS:
        d = defs[c["exerciseId"]]
        assert c["level"] in d.levels, c["configKey"]
        assert c.get("variant") is None or c["variant"] in d.variants, c["configKey"]
