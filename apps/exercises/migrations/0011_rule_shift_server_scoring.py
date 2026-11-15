"""Rule Shift v1 now has a ported, golden-tested server scorer."""

from django.db import migrations

EXERCISES = ["rule-shift"]


def set_flag(value):
    def run(apps, schema_editor):
        apps.get_model("exercises", "ExerciseTaskVersion").objects.filter(exercise_id__in=EXERCISES, version=1).update(server_scoring=value)

    return run


class Migration(migrations.Migration):
    dependencies = [("exercises", "0010_symbol_matching_server_scoring")]
    operations = [migrations.RunPython(set_flag(True), set_flag(False))]
