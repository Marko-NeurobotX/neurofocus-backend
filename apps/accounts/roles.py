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
        # The consent texts (read-only). Who is eligible shows as the "valid consent" filter on results;
        # researchers still cannot open profiles (names, goals) or consent histories.
        "accounts.view_consentdocument",
    ],
    "Podrška": [
        "accounts.view_user",
        "accounts.change_user",
        "accounts.view_profile",
        "accounts.view_preferences",
    ],
}


# Permissions removed from a role in a later version are taken away again on migrate.
REVOKED = {"Istraživač": ["accounts.view_consentevent", "accounts.view_profile"]}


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
        for p in REVOKED.get(name, []):
            app, codename = p.split(".")
            group.permissions.remove(*Permission.objects.filter(content_type__app_label=app, codename=codename))
