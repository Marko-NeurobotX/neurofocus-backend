"""Seeds the 12 exercises (EXERCISE_META) and their v1 task versions (TASK_VERSIONS)."""

from django.db import migrations

ALL = ["beginner", "intermediate", "advanced", "adaptive"]
FIXED = ["beginner", "intermediate", "advanced"]

EXERCISES = [
    ("stroop", "attention", "established", 3, ALL, []),
    ("visual-search", "attention", "established", 4, ALL, []),
    ("sustained-attention", "attention", "established", 3, FIXED, []),
    ("memory-grid", "memory", "established", 4, ALL, ["forward", "reverse", "pattern"]),
    ("n-back", "memory", "established", 4, ALL, ["position", "symbol"]),
    ("sequence-recall", "memory", "inspired", 4, ALL, []),
    ("go-no-go", "control", "established", 3, ALL, ["shapes", "letters"]),
    ("task-switching", "control", "established", 4, ALL, []),
    ("flanker", "control", "established", 3, ALL, []),
    ("symbol-matching", "speed", "inspired", 2, ALL, []),
    ("rule-shift", "speed", "inspired", 4, FIXED, []),
    ("pattern-recognition", "speed", "exploratory", 5, ALL, []),
]

# Only exercises with a ported, golden-tested server scorer.
SERVER_SCORED = {"stroop"}


def seed(apps, schema_editor):
    Definition = apps.get_model("exercises", "ExerciseDefinition")
    Version = apps.get_model("exercises", "ExerciseTaskVersion")
    for id_, cat, ev, minutes, levels, variants in EXERCISES:
        d, _ = Definition.objects.update_or_create(
            id=id_, defaults={"category": cat, "evidence": ev, "minutes": minutes, "levels": levels, "variants": variants}
        )
        Version.objects.update_or_create(
            exercise=d, version=1, defaults={"server_scoring": id_ in SERVER_SCORED, "notes": "Početna verzija (frontend TASK_VERSIONS = 1)."}
        )


class Migration(migrations.Migration):
    dependencies = [("exercises", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
