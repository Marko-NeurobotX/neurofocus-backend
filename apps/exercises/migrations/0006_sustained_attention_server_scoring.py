"""Sustained Attention (SART) v1 now has a ported, golden-tested server scorer."""

from django.db import migrations


def set_flag(value):
    def run(apps, schema_editor):
        apps.get_model("exercises", "ExerciseTaskVersion").objects.filter(exercise_id="sustained-attention", version=1).update(server_scoring=value)

    return run


class Migration(migrations.Migration):
    dependencies = [("exercises", "0005_task_switching_server_scoring")]
    operations = [migrations.RunPython(set_flag(True), set_flag(False))]
