"""Password reset: non-enumeration, single use, expiry, validation, rate limits, no token leaks."""

import logging
import re
from datetime import datetime, timedelta

import pytest
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from rest_framework.test import APIClient

from .conftest import PASSWORD

pytestmark = pytest.mark.django_db
REQ = "/api/v1/auth/password-reset/"
CONFIRM = "/api/v1/auth/password-reset/confirm/"
NEW = "nova-sigurna-lozinka-2026"


def link_parts():
    body = mail.outbox[-1].body
    m = re.search(r"/account/reset\?uid=([^&\s]+)&token=([^\s]+)", body)
    assert m, body
    return m.group(1), m.group(2)


def test_same_answer_for_existing_and_unknown_addresses(client, user):
    a = client.post(REQ, {"email": user.email}, format="json")
    b = client.post(REQ, {"email": "nikoga-nema@example.test"}, format="json")
    assert a.status_code == b.status_code == 202
    assert a.json() == b.json()
    assert len(mail.outbox) == 1 and mail.outbox[0].to == [user.email]


def test_inactive_or_unusable_accounts_get_no_email(client, make_user):
    make_user("off@example.test", is_active=False)
    u = make_user("nopw@example.test")
    u.set_unusable_password()
    u.save()
    for e in ("off@example.test", "nopw@example.test"):
        assert client.post(REQ, {"email": e}, format="json").status_code == 202
    assert mail.outbox == []


def test_email_is_montenegrin_and_points_at_the_app(client, user, settings):
    client.post(REQ, {"email": user.email.upper()}, format="json")  # case-insensitive
    msg = mail.outbox[0]
    assert msg.subject == "NeuroFocus: promjena lozinke"
    assert f"{settings.FRONTEND_URL}/account/reset?uid=" in msg.body and "samo jednom" in msg.body


def test_reset_works_once_and_old_sessions_end(client, user, auth):
    assert auth.get("/api/v1/me/").status_code == 200
    client.post(REQ, {"email": user.email}, format="json")
    uid, token = link_parts()
    assert client.post(CONFIRM, {"uid": uid, "token": token, "newPassword": NEW}, format="json").status_code == 204
    user.refresh_from_db()
    assert user.check_password(NEW) and not user.check_password(PASSWORD)
    # Single use: the same link no longer works.
    again = client.post(CONFIRM, {"uid": uid, "token": token, "newPassword": "jos-jedna-lozinka-99"}, format="json")
    assert again.status_code == 400 and "istekao" in str(again.json()["error"]["fields"])
    # Sessions opened with the old password are no longer valid.
    assert auth.get("/api/v1/me/").status_code == 403
    assert client.post("/api/v1/auth/login/", {"email": user.email, "password": NEW}, format="json").status_code == 200


def test_expired_link_is_refused(client, user, settings, monkeypatch):
    client.post(REQ, {"email": user.email}, format="json")
    uid, token = link_parts()
    later = datetime.now() + timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT + 60)
    monkeypatch.setattr(default_token_generator, "_now", lambda: later)
    r = client.post(CONFIRM, {"uid": uid, "token": token, "newPassword": NEW}, format="json")
    assert r.status_code == 400
    user.refresh_from_db()
    assert user.check_password(PASSWORD)


@pytest.mark.parametrize("uid,token", [("bm9wZQ", "abc-123"), ("!!!", "x"), ("", "")])
def test_bad_links_look_alike(client, uid, token):
    r = client.post(CONFIRM, {"uid": uid, "token": token, "newPassword": NEW}, format="json")
    assert r.status_code == 400


def test_token_for_another_user_is_refused(client, user, other):
    client.post(REQ, {"email": user.email}, format="json")
    _, token = link_parts()
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode

    r = client.post(CONFIRM, {"uid": urlsafe_base64_encode(force_bytes(other.pk)), "token": token, "newPassword": NEW}, format="json")
    assert r.status_code == 400


def test_weak_password_is_refused_and_link_stays_usable(client, user):
    client.post(REQ, {"email": user.email}, format="json")
    uid, token = link_parts()
    r = client.post(CONFIRM, {"uid": uid, "token": token, "newPassword": "kratka"}, format="json")
    assert r.status_code == 400 and "newPassword" in r.json()["error"]["fields"]
    assert client.post(CONFIRM, {"uid": uid, "token": token, "newPassword": NEW}, format="json").status_code == 204


def test_per_address_cap_is_silent(client, user, settings):
    for _ in range(settings.PASSWORD_RESET_PER_EMAIL_PER_HOUR + 1):
        assert client.post(REQ, {"email": user.email}, format="json").status_code == 202
    assert len(mail.outbox) == settings.PASSWORD_RESET_PER_EMAIL_PER_HOUR


def test_per_ip_throttle(client):
    codes = [client.post(REQ, {"email": f"x{i}@example.test"}, format="json").status_code for i in range(7)]
    assert codes[:5] == [202] * 5 and codes[-1] == 429


def test_csrf_is_required():
    c = APIClient(enforce_csrf_checks=True)
    r = c.post(REQ, {"email": "a@example.test"}, format="json")
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf"


def test_tokens_never_reach_the_log(client, user, caplog):
    caplog.set_level(logging.DEBUG)
    client.post(REQ, {"email": user.email}, format="json")
    uid, token = link_parts()
    client.post(CONFIRM, {"uid": uid, "token": token, "newPassword": NEW}, format="json")
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert token not in logged and uid not in logged and user.email not in logged


def test_malformed_email_is_a_validation_error_not_a_hint(client):
    r = client.post(REQ, {"email": "nije-email"}, format="json")
    assert r.status_code == 400
