"""
Deployment behind the Vercel proxy: the frontend on https://<project>.vercel.app
forwards /api/* to this backend on its own host.

- API responses must never be cached by a proxy or CDN (Vercel caches external
  rewrites by default), or one user could receive another user's response.
- Signing in through the proxy must pass Django's CSRF origin check when the
  Vercel origin is in DJANGO_CSRF_TRUSTED_ORIGINS, and fail for any other origin.
"""

import pytest
from django.test import Client, override_settings

from tests.conftest import PASSWORD

pytestmark = pytest.mark.django_db

BACKEND_HOST = "api.example.test"
FRONTEND = "https://neurofocus-demo.vercel.app"


def no_store(response):
    cache = response.headers.get("Cache-Control", "")
    return "no-store" in cache and "private" in cache and "Cookie" in response.headers.get("Vary", "")


def test_api_responses_forbid_caching(client, auth):
    assert no_store(client.get("/api/v1/exercises/"))  # public catalogue
    assert no_store(auth.get("/api/v1/me/"))  # personal data
    assert no_store(client.get("/api/v1/me/"))  # 403 as well
    assert no_store(client.post("/api/v1/auth/login/", {}, format="json"))  # errors (CSRF refusal) too


def test_other_pages_are_left_alone(client):
    assert "no-store" not in client.get("/static/does-not-exist.css").headers.get("Cache-Control", "")


@override_settings(ALLOWED_HOSTS=[BACKEND_HOST], CSRF_TRUSTED_ORIGINS=[FRONTEND])
@pytest.mark.parametrize("origin,status", [(FRONTEND, 200), ("https://evil.example", 403)])
def test_sign_in_through_the_proxy(make_user, origin, status):
    user = make_user()
    browser = Client(enforce_csrf_checks=True, HTTP_HOST=BACKEND_HOST)
    token = browser.get("/api/v1/auth/csrf/", secure=True).json()["csrfToken"]
    r = browser.post(
        "/api/v1/auth/login/", {"email": user.email, "password": PASSWORD}, content_type="application/json",
        secure=True, HTTP_ORIGIN=origin, HTTP_X_CSRFTOKEN=token,
    )
    assert r.status_code == status, r.content
    assert no_store(r)
