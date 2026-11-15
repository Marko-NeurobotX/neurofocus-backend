import pytest
from django.core.management import call_command

from apps.exercises.models import ExerciseDefinition, ExerciseTaskVersion
from apps.exercises.scoring import SCORERS

pytestmark = pytest.mark.django_db


def test_no_missing_migrations():
    call_command("makemigrations", "--check", "--dry-run", verbosity=0)


def test_seeded_reference_data_matches_frontend():
    assert ExerciseDefinition.objects.count() == 12
    assert ExerciseTaskVersion.objects.filter(version=1).count() == 12
    # The flag shown in the catalogue must say exactly which exercises have a registered server scorer.
    flagged = set(ExerciseTaskVersion.objects.filter(server_scoring=True).values_list("exercise_id", "version"))
    assert flagged == set(SCORERS)
    assert ExerciseDefinition.objects.get(pk="rule-shift").levels == ["beginner", "intermediate", "advanced"]


def test_openapi_schema_generates(tmp_path):
    out = tmp_path / "schema.yml"
    call_command("spectacular", "--file", str(out), "--validate", "--fail-on-warn")
    text = out.read_text()
    for path in ("/api/v1/auth/login/", "/api/v1/exercise-results/", "/api/v1/analytics/trend/", "/api/v1/me/export/"):
        assert path in text
