# Deploying NeuroFocus

This document covers configuration only; nothing here has been deployed. Everything below is free software.

Frontend on Vercel and only the backend on your own server: see [VERCEL_I_VLASTITI_SERVER.md](VERCEL_I_VLASTITI_SERVER.md) (step by step, in Montenegrin).

## Shape

```
browser ──HTTPS──▶ nginx ─┬─ /api/, /admin/ ─▶ gunicorn → Django (127.0.0.1:8000) ─▶ PostgreSQL
                          ├─ /static/        ─▶ files from `collectstatic`
                          └─ everything else ─▶ Next.js (127.0.0.1:3000)
```

- **One origin.** The session cookie is first-party and HttpOnly, so no CORS configuration is needed and none is installed.
- **Rewrite.** The Next.js `/api` rewrite in `next.config.ts` is used only in development; in production nginx sends `/api/` to Django directly.
- **Ports.** Django and Next.js listen on localhost only; nginx is the single entry point.

## Settings (environment variables)

Copy `.env.production.example` to `.env` on the server and fill it in.

| Setting | Production value | Why |
| --- | --- | --- |
| `DJANGO_DEBUG` | `false` | No debug pages, so no stack traces or settings are shown. |
| `DJANGO_SECRET_KEY` | 50+ random characters | Signs sessions, CSRF and reset tokens. Django **refuses to start** with a short or `dev-` key. |
| `DJANGO_ALLOWED_HOSTS` | `example.org` | Host header check. `*` is refused. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://example.org` | The page's origin. |
| `DJANGO_SECURE_COOKIES` | `true` | `Secure` on session and CSRF cookies. Required in production. |
| `DJANGO_SSL_REDIRECT` | `true` | HTTP→HTTPS, using `X-Forwarded-Proto` from nginx. |
| `DJANGO_HSTS_SECONDS` | `2592000` | 30 days. Increase once HTTPS is known to be stable. |
| `DJANGO_HSTS_INCLUDE_SUBDOMAINS`, `DJANGO_HSTS_PRELOAD` | `false` | Domain-wide decisions. Turn them on only if every subdomain is HTTPS-only. Django's deploy-check warnings for these two (W005, W021) are silenced deliberately. |
| `DJANGO_CACHE` | `db` | Throttles and reset caps shared by all gunicorn workers, without Redis (`manage.py createcachetable`). |
| `POSTGRES_*` | | Database. `POSTGRES_SSLMODE=require` if it runs on another machine. |
| `NEUROFOCUS_FRONTEND_URL` | `https://example.org` | Base of password-reset links. |
| `DJANGO_EMAIL_*`, `DJANGO_DEFAULT_FROM_EMAIL` | an SMTP provider | Password-reset emails. In development they go to `var/emails/` instead. |
| `DJANGO_PASSWORD_RESET_TIMEOUT` | `3600` | How long a reset link is valid, in seconds. Links are also single-use. |
| `THROTTLE_AUTH` | `10/min` | Logins and registrations per client IP. Behind one NAT (a computer lab), a whole class shares one IP: for an in-class session set e.g. `60/min`, then lower it again. nginx passes the real client address in `X-Forwarded-For`. |
| `THROTTLE_SUBMIT`, `THROTTLE_PASSWORD_RESET`, `THROTTLE_PASSWORD_RESET_CONFIRM` | `120/hour`, `5/hour`, `10/hour` | Result submissions per user; reset requests and confirmations per client IP. |

Fixed regardless of environment:
- **Session cookie:** `HttpOnly`, `SameSite=Lax`, 14 days.
- **CSRF cookie:** readable by the page, so it can echo `X-CSRFToken`.
- **Headers:** `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: same-origin`, and COOP `same-origin`.

Run the deployment check with the production `.env` loaded. It must report no issues.

```bash
.venv/bin/python manage.py check --deploy --fail-level WARNING
```

## First install (outline)

```bash
# backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createcachetable
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/python manage.py createsuperuser
sudo cp deploy/neurofocus-backend.service /etc/systemd/system/ && sudo systemctl enable --now neurofocus-backend

# frontend
npm ci && npm run build
sudo cp ../neurofocus-backend/deploy/neurofocus-frontend.service /etc/systemd/system/ && sudo systemctl enable --now neurofocus-frontend

# nginx + a free certificate (e.g. certbot), using deploy/nginx.conf.example
```

## Secrets

- **Where they live:** only in `.env` on the server, with mode 600, owned by the service user. They are never committed (`.gitignore` covers `.env`).
- **Rotating the secret key:** this signs everyone out and invalidates outstanding reset links.
- **Admin accounts:** use separate personal admin accounts. Staff roles are defined in `apps/accounts/roles.py`.

## Backups

- **Script:** `scripts/backup.sh` writes a compressed `pg_dump` (owner-only permissions), checks that it is readable, and keeps 14 days by default. Run it nightly from cron.
- **Restore test:** periodically restore a backup into a scratch database and run `manage.py check`.
- **Off-server copies:** backups contain personal data. Copies kept elsewhere must be encrypted, and deleted on the same schedule.

## Logging

- **Format:** gunicorn logs request paths without query strings.
- **Reset tokens:** they are never logged. The reset page's URL is excluded from nginx access logs, and Django logs only that a reset email was sent, never the address, token or link.
