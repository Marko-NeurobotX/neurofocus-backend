"""Flanker v1 now has a ported, golden-tested server scorer."""

from django.db import migrations


def enable(apps, schema_editor):
    apps.get_model("exercises", "ExerciseTaskVersion").objects.filter(exercise_id="flanker", version=1).update(server_scoring=True)


def disable(apps, schema_editor):
    apps.get_model("exercises", "ExerciseTaskVersion").objects.filter(exercise_id="flanker", version=1).update(server_scoring=False)


class Migration(migrations.Migration):
    dependencies = [("exercises", "0002_seed_exercises")]
    operations = [migrations.RunPython(enable, disable)]
