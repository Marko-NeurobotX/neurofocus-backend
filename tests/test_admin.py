import uuid

import pytest

from apps.accounts import consent
from django.contrib.auth.models import Group, Permission
from django.test import Client

from apps.analytics.models import DistractionEvent
from apps.exercises.models import ExerciseResult

pytestmark = pytest.mark.django_db


@pytest.fixture
def stored(auth, stroop_payload):
    p = stroop_payload()
    assert auth.post("/api/v1/exercise-results/", p, format="json").status_code == 201
    return ExerciseResult.objects.get(pk=p["id"])


def staff(make_user, *groups, perms=()):
    u = make_user(is_staff=True)
    for g in groups:
        u.groups.add(Group.objects.get(name=g))
    for p in perms:
        app, code = p.split(".")
        u.user_permissions.add(Permission.objects.get(content_type__app_label=app, codename=code))
    c = Client()
    c.force_login(u)
    return c


def test_roles_exist_after_migrate():
    researcher = Group.objects.get(name="Istraživač")
    codes = set(researcher.permissions.values_list("codename", flat=True))
    assert {"view_exerciseresult", "view_trial_details", "export_results"} <= codes
    assert "view_sensitive_notes" not in codes
    support = set(Group.objects.get(name="Podrška").permissions.values_list("codename", flat=True))
    assert "view_exerciseresult" not in support and "view_user" in support


def test_dashboard_renders_for_superuser(make_user, stored):
    c = Client()
    c.force_login(make_user(is_staff=True, is_superuser=True))
    r = c.get("/admin/")
    assert r.status_code == 200
    body = r.content.decode()
    assert "Rezultati vježbi" in body and "Provjera rezultata" in body


def test_non_staff_cannot_open_admin(make_user):
    c = Client()
    c.force_login(make_user())
    assert c.get("/admin/").status_code == 302


def test_researcher_sees_trials_support_does_not(make_user, stored):
    url = f"/admin/exercises/exerciseresult/{stored.pk}/change/"
    r = staff(make_user, "Istraživač").get(url)
    assert r.status_code == 200 and "word=" in r.content.decode()
    assert staff(make_user, "Podrška").get(url).status_code == 403


def test_trials_hidden_without_trial_permission(make_user, stored):
    c = staff(make_user, perms=["exercises.view_exerciseresult"])
    r = c.get(f"/admin/exercises/exerciseresult/{stored.pk}/change/")
    assert r.status_code == 200
    assert "word=" not in r.content.decode()  # no trial stimuli rendered


def test_result_list_filters(make_user, stored):
    c = staff(make_user, "Istraživač")
    for q in ("", "?level__exact=beginner", "?validation_status__exact=verified", f"?exercise__id__exact=stroop", "?task_version=1"):
        assert c.get(f"/admin/exercises/exerciseresult/{q}").status_code == 200


def test_csv_export_requires_permission_and_consent(make_user, user, stored):
    data = {"action": "export_results_csv", "_selected_action": [str(stored.pk)]}

    # Without recorded research consent nothing is exported, and the response says how much was left out.
    r = staff(make_user, "Istraživač").post("/admin/exercises/exerciseresult/", data)
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv")
    assert r["X-Excluded-Without-Consent"] == "1"
    assert len(b"".join(r.streaming_content).decode().strip().splitlines()) == 1  # header only

    consent.grant(user, consent.current_document().version)
    r = staff(make_user, "Istraživač").post("/admin/exercises/exerciseresult/", data)
    rows = b"".join(r.streaming_content).decode().strip().splitlines()
    assert rows[0].startswith("participant,result_id,exercise") and len(rows) == 2
    assert rows[1].startswith("p-") and "@" not in rows[1] and str(user.pk) not in rows[1]  # pseudonymous

    trials = staff(make_user, "Istraživač").post("/admin/exercises/exerciseresult/", {**data, "action": "export_trials_csv"})
    assert len(b"".join(trials.streaming_content).decode().strip().splitlines()) == 25

    viewer = staff(make_user, perms=["exercises.view_exerciseresult"])
    r = viewer.post("/admin/exercises/exerciseresult/", data)
    assert not r.get("Content-Type", "").startswith("text/csv")


def test_distraction_notes_need_sensitive_permission(make_user, user):
    e = DistractionEvent.objects.create(id=uuid.uuid4(), user=user, at="2026-11-10T20:00:00Z", trigger="stress", kind="urge",
                                        outcome="resisted", note="TAJNA-BILJESKA")
    url = f"/admin/analytics/distractionevent/{e.pk}/change/"
    assert "TAJNA-BILJESKA" not in staff(make_user, "Istraživač").get(url).content.decode()
    assert "TAJNA-BILJESKA" in staff(make_user, "Istraživač", perms=["accounts.view_sensitive_notes"]).get(url).content.decode()


def test_profile_staff_note_hidden(make_user, user):
    user.profile.staff_note = "INTERNO-123"
    user.profile.save()
    url = f"/admin/accounts/profile/{user.pk}/change/"
    support = staff(make_user, "Podrška")
    assert support.get(url).status_code == 200
    assert "INTERNO-123" not in support.get(url).content.decode()
    assert "INTERNO-123" in staff(make_user, "Podrška", perms=["accounts.view_sensitive_notes"]).get(url).content.decode()
