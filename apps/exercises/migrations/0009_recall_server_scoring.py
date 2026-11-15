"""Memory Grid and Sequence Recall v1 now have a ported, golden-tested server scorer."""

from django.db import migrations

EXERCISES = ["memory-grid", "sequence-recall"]


def set_flag(value):
    def run(apps, schema_editor):
        apps.get_model("exercises", "ExerciseTaskVersion").objects.filter(exercise_id__in=EXERCISES, version=1).update(server_scoring=value)

    return run


class Migration(migrations.Migration):
    dependencies = [("exercises", "0008_n_back_server_scoring")]
    operations = [migrations.RunPython(set_flag(True), set_flag(False))]
