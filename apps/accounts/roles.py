"""
Staff roles, created idempotently after every migrate.

- Istraživač (researcher): results, trials, export, focus/distractions — but not personal notes.
- Podrška (support): users and profiles for account help — no behavioural data.
Sensitive notes need the separate 'accounts.view_sensitive_notes' permission, granted per person.
"""

ROLES = {
    "Istraživač": [
        "exercises.view_exerciseresult",
        "exercises.view_trial_details",
        "exercises.export_results",
        "exercises.view_exercisedefinition",
        "exercises.view_exerciseconfiguration",
        "exercises.view_exercisetaskversion",
        "exercises.view_programrun",
        "analytics.view_focussession",
        "analytics.view_distractionevent",
    ],
    "Podrška": [
        "accounts.view_user",
        "accounts.change_user",
        "accounts.view_profile",
        "accounts.view_preferences",
    ],
}


def ensure_roles(**kwargs):
    from django.contrib.auth.models import Group, Permission

    for name, perms in ROLES.items():
        group, _ = Group.objects.get_or_create(name=name)
        objs = []
        for p in perms:
            app, codename = p.split(".")
            perm = Permission.objects.filter(content_type__app_label=app, codename=codename).first()
            if perm:
                objs.append(perm)
        group.permissions.add(*objs)
