"""Production configuration: secure defaults, refusal of unsafe settings, and Django's deploy check."""

import os
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROD = {
    "DJANGO_DEBUG": "false",
    "DJANGO_SECRET_KEY": secrets.token_urlsafe(64),
    "DJANGO_ALLOWED_HOSTS": "neurofocus.example.org",
    "DJANGO_CSRF_TRUSTED_ORIGINS": "https://neurofocus.example.org",
    "DJANGO_SECURE_COOKIES": "true",
}


def run(code: str, **overrides):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "PYTEST"))}
    env.update(PROD | overrides)
    env["DJANGO_SETTINGS_MODULE"] = "config.settings"
    # .env must not leak development values into this check.
    env["NEUROFOCUS_SKIP_DOTENV"] = "1"
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)


def test_production_values():
    r = run(
        "import django; django.setup(); from django.conf import settings as s;"
        "print(s.DEBUG, s.SESSION_COOKIE_SECURE, s.SESSION_COOKIE_HTTPONLY, s.CSRF_COOKIE_SECURE, s.SECURE_SSL_REDIRECT,"
        " s.SECURE_HSTS_SECONDS > 0, s.SECURE_PROXY_SSL_HEADER, s.X_FRAME_OPTIONS, s.SECURE_REFERRER_POLICY, s.ALLOWED_HOSTS,"
        " s.CSRF_TRUSTED_ORIGINS, s.EMAIL_BACKEND.rsplit('.', 2)[-2])"
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == (
        "False True True True True True ('HTTP_X_FORWARDED_PROTO', 'https') DENY same-origin "
        "['neurofocus.example.org'] ['https://neurofocus.example.org'] smtp"
    )


def test_deploy_check_passes():
    r = subprocess.run(
        [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
        cwd=ROOT,
        env={**{k: v for k, v in os.environ.items() if not k.startswith("DJANGO_")}, **PROD, "NEUROFOCUS_SKIP_DOTENV": "1"},
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "no issues" in r.stdout


def test_refuses_weak_secret_open_hosts_and_insecure_cookies():
    for overrides, message in [
        ({"DJANGO_SECRET_KEY": "dev-short"}, "DJANGO_SECRET_KEY"),
        ({"DJANGO_SECRET_KEY": ""}, ""),
        ({"DJANGO_ALLOWED_HOSTS": "*"}, "DJANGO_ALLOWED_HOSTS"),
        ({"DJANGO_SECURE_COOKIES": "false"}, "Secure cookies"),
    ]:
        r = run("import django; django.setup()", **overrides)
        assert r.returncode != 0, overrides
        assert message in r.stderr


def test_shared_cache_for_several_workers():
    r = run("import django; django.setup(); from django.conf import settings as s; print(s.CACHES['default']['BACKEND'])", DJANGO_CACHE="db")
    assert r.stdout.strip() == "django.core.cache.backends.db.DatabaseCache"
