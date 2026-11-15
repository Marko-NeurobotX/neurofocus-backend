"""Admin sign-in flows and role boundaries, through Django's real admin views."""

import pytest
from django.contrib.auth.models import Group
from django.test import Client

from apps.exercises.models import ExerciseResult

pytestmark = pytest.mark.django_db
PASSWORD = "admin-lozinka-2026"


def staff_user(make_user, *groups, superuser=False):
    u = make_user(password=PASSWORD, is_staff=True, is_superuser=superuser)
    for g in groups:
        u.groups.add(Group.objects.get(name=g))
    return u


def login(client, user, url="/admin/login/"):
    return client.post(url, {"username": user.email, "password": PASSWORD})


def test_direct_admin_login_lands_on_dashboard(make_user):
    c = Client()
    r = login(c, staff_user(make_user, superuser=True))
    assert r.status_code == 302 and r["Location"] == "/admin/"
    assert c.get("/admin/").status_code == 200


def test_login_with_next_still_honours_next(make_user):
    c = Client()
    r = login(c, staff_user(make_user, superuser=True), "/admin/login/?next=/admin/exercises/exerciseresult/")
    assert r["Location"] == "/admin/exercises/exerciseresult/"


def test_already_authenticated_admin_visiting_login_goes_to_dashboard(make_user):
    c = Client()
    c.force_login(staff_user(make_user, superuser=True))
    r = c.get("/admin/login/")
    assert r.status_code == 302 and r["Location"] == "/admin/"


def test_logout_and_login_again(make_user):
    u = staff_user(make_user, superuser=True)
    c = Client()
    login(c, u)
    assert c.post("/admin/logout/").status_code in (200, 302)
    assert c.get("/admin/").status_code == 302  # back to the login page
    assert login(c, u)["Location"] == "/admin/"


def test_wrong_password_stays_on_login(make_user):
    u = staff_user(make_user, superuser=True)
    r = Client().post("/admin/login/", {"username": u.email, "password": "pogresna"})
    assert r.status_code == 200 and b"id_password" in r.content


def test_non_staff_cannot_enter_admin(make_user):
    u = make_user(password=PASSWORD)
    c = Client()
    r = login(c, u)
    assert r.status_code == 200  # Django refuses non-staff accounts on the admin login form
    assert c.get("/admin/").status_code == 302


@pytest.mark.parametrize(
    "role,results,users,distractions",
    [("Istraživač", 200, 403, 200), ("Podrška", 403, 200, 403)],
)
def test_role_boundaries_after_direct_login(make_user, user, stroop_payload, auth, role, results, users, distractions):
    auth.post("/api/v1/exercise-results/", stroop_payload(), format="json")
    rid = ExerciseResult.objects.get().pk
    c = Client()
    assert login(c, staff_user(make_user, role))["Location"] == "/admin/"
    assert c.get("/admin/").status_code == 200
    assert c.get(f"/admin/exercises/exerciseresult/{rid}/change/").status_code == results
    assert c.get("/admin/accounts/user/").status_code == users
    assert c.get("/admin/analytics/distractionevent/").status_code == distractions


def test_unexpected_api_error_is_json(auth, monkeypatch):
    from apps.analytics import services

    def boom(*a, **k):
        raise RuntimeError("database exploded")

    monkeypatch.setattr(services, "summary", boom)
    c = auth
    c.raise_request_exception = False
    r = c.get("/api/v1/analytics/summary/")
    assert r.status_code == 500
    assert r.json() == {"error": {"code": "server_error", "message": "Na serveru je došlo do neočekivane greške."}}
    assert "exploded" not in r.content.decode()
