"""
NeuroFocus backend settings. All secrets and environment-specific values come
from environment variables (see .env.example). Defaults are safe for local
development only.
"""

from pathlib import Path

from django.urls import reverse_lazy

from .env import env, env_bool, env_list, load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DEBUG = env_bool("DJANGO_DEBUG", False)
SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-only-insecure-key" if DEBUG else None)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

INSTALLED_APPS = [
    "unfold",
    "unfold.contrib.filters",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "apps.accounts",
    "apps.exercises",
    "apps.analytics",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "config.middleware.ApiErrorMiddleware",
]

# Django's own login views are only used by the admin. Without ?next=, send
# administrators to the Unfold dashboard (the default /accounts/profile/ is a 404).
LOGIN_URL = "admin:login"
LOGIN_REDIRECT_URL = "admin:index"

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "neurofocus"),
        "USER": env("POSTGRES_USER", ""),
        "PASSWORD": env("POSTGRES_PASSWORD", ""),
        "HOST": env("POSTGRES_HOST", ""),
        "PORT": env("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
        "ATOMIC_REQUESTS": False,
    }
}

AUTH_USER_MODEL = "accounts.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "sr-latn"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# --- Sessions, cookies and CSRF ------------------------------------------------
# Authentication uses Django's session cookie (HttpOnly). The Next.js frontend
# reaches the API on the same origin through a reverse proxy (/api → Django),
# so cookies are first-party and no token is ever stored in localStorage.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", not DEBUG)
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
CSRF_COOKIE_HTTPONLY = False  # the frontend reads it and echoes it in X-CSRFToken
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", not DEBUG)
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "http://localhost:3000")
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30

# Throttling uses the default local-memory cache: no Redis needed.
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# --- Email and password reset ---------------------------------------------
# Development: messages are written to files in var/emails/ (gitignored), never to the
# log or console, because they contain reset links. Production: any SMTP provider.
EMAIL_BACKEND = env(
    "DJANGO_EMAIL_BACKEND",
    "django.core.mail.backends.filebased.EmailBackend" if DEBUG else "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_FILE_PATH = env("DJANGO_EMAIL_FILE_PATH", str(BASE_DIR / "var" / "emails"))
EMAIL_HOST = env("DJANGO_EMAIL_HOST", "localhost")
EMAIL_PORT = int(env("DJANGO_EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("DJANGO_EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("DJANGO_EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("DJANGO_EMAIL_USE_TLS", True)
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = env("DJANGO_DEFAULT_FROM_EMAIL", "NeuroFocus <no-reply@localhost>")
# Reset links point at the Next.js app (same origin as the API in production).
FRONTEND_URL = env("NEUROFOCUS_FRONTEND_URL", "http://localhost:3000").rstrip("/")
# Seconds a reset link stays valid. Links are also single-use: they stop working once the password changes.
PASSWORD_RESET_TIMEOUT = int(env("DJANGO_PASSWORD_RESET_TIMEOUT", str(60 * 60)))
# Extra, silent cap per email address (on top of the per-IP throttle), against mail flooding.
PASSWORD_RESET_PER_EMAIL_PER_HOUR = int(env("PASSWORD_RESET_PER_EMAIL_PER_HOUR", "3"))

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "apps.exercises.pagination.Pagination",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.accounts.errors.exception_handler",
    "DEFAULT_THROTTLE_RATES": {
        "auth": env("THROTTLE_AUTH", "10/min"),
        "submit": env("THROTTLE_SUBMIT", "120/hour"),
        "password_reset": env("THROTTLE_PASSWORD_RESET", "5/hour"),
        "password_reset_confirm": env("THROTTLE_PASSWORD_RESET_CONFIRM", "10/hour"),
    },
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "NeuroFocus API",
    "DESCRIPTION": (
        "REST API for the NeuroFocus frontend. Authentication uses Django session "
        "cookies; unsafe methods require the X-CSRFToken header. JSON field names "
        "follow the frontend contracts (camelCase, src/domain/types.ts)."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "ENUM_NAME_OVERRIDES": {"RecordSourceEnum": ["user"]},
    "SCHEMA_PATH_PREFIX": r"/api/v1",
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
    "TAGS": [
        {"name": "auth", "description": "Session login/registration. `GET /auth/csrf/` first, then send `X-CSRFToken` on every POST/PUT/PATCH/DELETE."},
        {"name": "me", "description": "Profile, preferences, data export and account deletion."},
        {"name": "exercises", "description": "Exercise catalogue."},
        {"name": "exercise-results", "description": "Schema-3 results. Client UUID = idempotency key."},
        {"name": "program-runs", "description": "Programme runs (upsert by id)."},
        {"name": "focus-sessions", "description": "Focus timer sessions with their interruptions."},
        {"name": "distractions", "description": "Interruptions and urges."},
        {"name": "analytics", "description": "Per-user aggregates of stored records. No composite scores."},
    ],
}

# --- Admin (Django Unfold) -------------------------------------------------------
UNFOLD = {
    "SITE_TITLE": "NeuroFocus admin",
    "SITE_HEADER": "NeuroFocus",
    "SITE_SYMBOL": "neurology",
    "SHOW_HISTORY": True,
    "DASHBOARD_CALLBACK": "apps.analytics.dashboard.dashboard_callback",
    "COLORS": {
        "primary": {
            "50": "238 242 255", "100": "224 231 255", "200": "199 210 254", "300": "165 180 252",
            "400": "124 155 255", "500": "47 91 234", "600": "36 72 199", "700": "30 58 160",
            "800": "30 50 130", "900": "28 42 100", "950": "18 26 60",
        },
    },
    "SIDEBAR": {
        "show_search": True,
        "navigation": [
            {
                "title": "Pregled",
                "items": [{"title": "Kontrolna tabla", "icon": "dashboard", "link": reverse_lazy("admin:index")}],
            },
            {
                "title": "Korisnici",
                "items": [
                    {"title": "Korisnici", "icon": "person", "link": reverse_lazy("admin:accounts_user_changelist")},
                    {"title": "Profili", "icon": "badge", "link": reverse_lazy("admin:accounts_profile_changelist")},
                    {"title": "Grupe i prava", "icon": "shield_person", "link": reverse_lazy("admin:auth_group_changelist")},
                ],
            },
            {
                "title": "Vježbe",
                "items": [
                    {"title": "Rezultati", "icon": "lab_profile", "link": reverse_lazy("admin:exercises_exerciseresult_changelist")},
                    {"title": "Definicije vježbi", "icon": "category", "link": reverse_lazy("admin:exercises_exercisedefinition_changelist")},
                    {"title": "Postavke (configKey)", "icon": "tune", "link": reverse_lazy("admin:exercises_exerciseconfiguration_changelist")},
                    {"title": "Programi", "icon": "route", "link": reverse_lazy("admin:exercises_programrun_changelist")},
                ],
            },
            {
                "title": "Fokus i balans",
                "items": [
                    {"title": "Sesije fokusa", "icon": "timer", "link": reverse_lazy("admin:analytics_focussession_changelist")},
                    {"title": "Ometanja i porivi", "icon": "notifications_paused", "link": reverse_lazy("admin:analytics_distractionevent_changelist")},
                ],
            },
        ],
    },
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"apps": {"handlers": ["console"], "level": "INFO"}},
}


