# NeuroFocus backend

Django + DRF API, PostgreSQL storage and a Django Unfold admin for the
[NeuroFocus](../neurofocus) frontend. The JSON shapes follow the frontend
contracts in `src/domain/types.ts` (schema-3 `ExerciseResult`, `TrialRecord`,
`FocusSession`, `DistractionEvent`, `ProgramRun`, `Profile`, `Preferences`).

NeuroFocus is not a medical tool. The API stores what the user did and
aggregates it. It produces no composite "brain score", no diagnosis and no
improvement percentages, and it compares results only within one
`configKey` + `taskVersion`.

**Status:** all 12 exercises (task version 1) are verified end to end: submission, validation, server re-scoring and analytics, golden-tested against the frontend's own scoring and run in a real browser against this API. A result is `unverified` only for a future task version that has no server port yet.

## Stack

- Python 3.14 and Django 6.0 (Python 3.12+ works)
- Django REST Framework 3.18 and drf-spectacular 0.30 (OpenAPI 3)
- PostgreSQL 16+ (developed on 18)
- django-unfold for the admin
- pytest and pytest-django

There is no Redis, Celery, GraphQL or external AI service.

## Install and run

```bash
cd neurofocus-backend
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env          # then set DJANGO_SECRET_KEY
```

### Database

You have two options.

**Local PostgreSQL** (for example Homebrew, over the Unix socket): leave
`POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_HOST` empty in `.env`, then create the database:

```bash
createdb neurofocus
```

**Docker Compose:** start the container and use the commented Docker values in `.env.example`:

```bash
docker compose up -d db
```

### Migrate, create an admin, run

Migrating also seeds the 12 exercises and task version 1, and creates the staff roles.

```bash
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py runserver 8000
```

| URL | What |
| --- | --- |
| http://localhost:8000/admin/ | Unfold admin and overview dashboard |
| http://localhost:8000/api/docs/ | Swagger UI |
| http://localhost:8000/api/redoc/ | ReDoc |
| http://localhost:8000/api/schema/ | OpenAPI YAML (a snapshot is committed as `schema.yml`) |

### Tests

The tests use PostgreSQL. pytest-django creates `test_neurofocus`, so the database user needs the `CREATEDB` privilege.

```bash
.venv/bin/pytest            # 943 tests
.venv/bin/pytest --create-db  # after changing migrations
```

### Regenerate the OpenAPI snapshot

```bash
.venv/bin/python manage.py spectacular --file schema.yml --validate --fail-on-warn
```

## Environment variables

| Variable | Default | Notes |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | none | Required when `DJANGO_DEBUG=false`. |
| `DJANGO_DEBUG` | `false` | |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | none | Include the Next.js origin, e.g. `http://localhost:3000`. |
| `DJANGO_SECURE_COOKIES` | `not DEBUG` | `Secure` flag on session and CSRF cookies. Must be true in production. |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_HOST` / `POSTGRES_PORT` | `neurofocus` / empty / empty / empty / `5432` | |

| `DJANGO_CACHE` | `locmem` | `db` shares throttles and the reset cap across gunicorn workers (`manage.py createcachetable`). |
| `NEUROFOCUS_FRONTEND_URL` | `http://localhost:3000` | Base of password-reset links. |
| `DJANGO_EMAIL_*`, `DJANGO_DEFAULT_FROM_EMAIL` | none | SMTP for reset emails in production. With `DEBUG=true`, emails are written to `var/emails/` (gitignored) instead. |
| `DJANGO_PASSWORD_RESET_TIMEOUT` | `3600` | Reset link lifetime in seconds. |

Secrets live only in `.env`, which is gitignored. Production settings (HTTPS, HSTS, cache, email, the checks that refuse to start with an unsafe configuration), gunicorn, nginx and backups are documented in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md), with a template in `.env.production.example`.

## Authentication: session cookies behind one origin

- **No tokens.** The browser holds an HttpOnly `sessionid` cookie (`SameSite=Lax`, `Secure` in production, 14 days). Nothing goes into `localStorage`.
- **CSRF.** Every unsafe method (POST, PUT, PATCH, DELETE) needs the `X-CSRFToken` header, and that includes login and registration.
  - The `csrftoken` cookie is readable by JavaScript on purpose.
  - Django rotates it on login, so read it again after logging in.
- **Same origin.** Next.js and Django should appear on one origin, so the cookies are first-party and need no CORS.
  - In development, Next.js proxies `/api/*` to Django.
  - In production, a reverse proxy (nginx, Caddy) routes `/api/` and `/admin/` to Django and everything else to Next.js.

### Next.js development proxy

This is already in the frontend's `next.config.ts`. Set `NEUROFOCUS_API_ORIGIN` to point it at a different backend.

```ts
// next.config.ts
const nextConfig = {
  skipTrailingSlashRedirect: true, // Django URLs end in "/"
  async rewrites() {
    return [{ source: "/api/:path*", destination: "http://127.0.0.1:8000/api/:path*/" }];
  },
};
```

### Client flow

```ts
const csrf = () => document.cookie.match(/(?:^|; )csrftoken=([^;]+)/)?.[1] ?? "";

await fetch("/api/v1/auth/csrf/", { credentials: "same-origin" }); // sets csrftoken
await fetch("/api/v1/auth/login/", {
  method: "POST",
  credentials: "same-origin",
  headers: { "Content-Type": "application/json", "X-CSRFToken": csrf() },
  body: JSON.stringify({ email, password }),
});
// later calls: same headers; read csrf() again after login
```

## API: `/api/v1/`

### Auth and account

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `auth/csrf/` | Set the CSRF cookie. Returns `{csrfToken}`. |
| POST | `auth/register/` | `{email, password, name?}` → 201 and the `me` payload; also logs the user in. |
| POST | `auth/login/` | `{email, password}` → 200 and the `me` payload. Rotates the session. |
| POST | `auth/logout/` | 204 |
| POST | `auth/password/` | `{currentPassword, newPassword}` → 204. The session stays valid. |
| POST | `auth/password-reset/` | `{email}` → always 202 with the same text, whether or not the account exists. Throttled per IP (5/hour) and silently capped per address (3/hour). Emails a link to `/account/reset?uid=…&token=…`. |
| POST | `auth/password-reset/confirm/` | `{uid, token, newPassword}` → 204. The token expires after `PASSWORD_RESET_TIMEOUT` and stops working once the password changes (single use). 400 `{token}` for an invalid link, 400 `{newPassword}` for a password the validators reject. Throttled 10/hour per IP. |
| GET | `me/` | `{id, email, isStaff, roles, dateJoined, profile, preferences}` |
| DELETE | `me/` | `{password}` → 204. Deletes the account and all of its data. |
| DELETE | `me/data/` | 204. Deletes every record and resets profile and preferences; the account and research consent stay (`repository.clearAll`). |
| GET / PATCH | `me/profile/` | `{name, goals, onboardedAt, timezone, researchConsent}`. `researchConsent` is true only for a valid consent to the current text version; PATCH true/false is kept for compatibility and is the same as granting the current version or withdrawing. |
| GET / POST | `me/consent/` | GET: `{valid, version, at, needsReconfirmation, document: {version, title, body, publishedAt}, history: [{action, version, at, source}]}`. POST `{granted: true, version}` grants consent to that text version (409 if it is no longer current); `{granted: false}` withdraws. Every decision is appended to the history. |
| GET / PATCH | `me/preferences/` | The frontend `Preferences` object (partial patch). |
| GET | `me/export/` | Everything stored for this user, in the `AppData` shape, trials included (downloads). |
| GET | `me/state/` | The app's working copy: like `me/export/` but results carry `trialCount` instead of trials. Loaded on every start. |

### Exercises and results

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `exercises/` | The 12 exercises, each with `taskVersion` and `serverScoring`. |
| POST | `exercise-results/` | Submit one schema-3 `ExerciseResult` (see below). |
| GET | `exercise-results/` | List, without trials. Filters: `exercise`, `config_key`, `level`, `task_version`, `validation`, `from`, `to`, `page`, `page_size` (max 200). |
| GET | `exercise-results/{id}/` | One result with its trials, in exactly the `TrialRecord` shape. |
| GET | `program-runs/` | List |
| GET / PUT | `program-runs/{id}/` | Upsert by client UUID (`saveProgramRun`). |

### Focus and distractions

| Method | Path | Purpose |
| --- | --- | --- |
| GET / POST | `focus-sessions/` | POST `{session, interruptions[]}`; both are stored in one transaction (`addSession`). |
| GET / POST | `distractions/` | POST takes a list (`addDistractions`); ids already stored are skipped. |
| DELETE | `distractions/{id}/` | `deleteDistraction` |

### Analytics

All analytics are scoped to the signed-in user.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `analytics/summary/?tz=` | Counts, focused minutes, active days, streak, validation counts, per-exercise counts. |
| GET | `analytics/exercises/{id}/` | One group per `(configKey, taskVersion)`: count, latest and previous result, best value (direction-aware), median of the last 5. |
| GET | `analytics/trend/?config_key=&task_version=&limit=` | The raw series inside one configuration, with `count`, `comparable` and `minimumForTrend` (2). |
| GET | `analytics/focus/?range=7d\|month\|week&tz=` | Day or ISO-week buckets in the user's timezone. |
| GET | `analytics/distractions/?days=&tz=` | Counts by trigger and origin, hour, weekday, and urge outcomes. Notes are never included. |
| GET | `analytics/activity/?range=7d\|month\|week&tz=` | Exercises, focus sessions, focused minutes, urges and interruptions per day or ISO week (session frequency), with totals. |
| GET | `analytics/overview/?tz=` | Dashboard in one request: summary, this week's totals, programme progress, 7-day Digital Balance, 5 latest results (no trials). |
| GET | `analytics/programs/` | Runs started, completed, abandoned and active per programme, plus the active run's progress. |

### Errors

Every error has the same shape, which maps directly onto the frontend `PersistError` codes:

```json
{"error": {"code": "validation", "message": "Neispravni podaci.", "fields": {"trials": ["trials[3].outcome: expected 'timeout'"]}}}
```

| Status | `code` |
| --- | --- |
| 400 | `validation` |
| 403 | `unauthorized` (not signed in), `csrf` or `forbidden` |
| 404 | `not_found` (also returned for other users' ids) |
| 409 | `conflict` |
| 429 | `throttled` |
| 500 | `server_error`. Any unexpected exception under `/api/` (`config/middleware.py`), with no internals in the body. A non-JSON 5xx therefore means Django did not answer at all. |

Throttles:
- `auth`: 10 per minute per IP, for login and register
- `submit`: 120 per hour per user, for result submission

### Result submission

The client UUID `id` is the idempotency key:

| Request | Response |
| --- | --- |
| New `id` | **201** |
| Same `id` and a byte-identical body (a retry) | **200** with the stored result |
| Same `id` with a different body, or another user's `id` | **409** |

Validation happens in layers:

1. **Contract.** A port of `validateExerciseResult()`:
   - schema 3, UUIDs, ISO-UTC timestamps, time order
   - `configKey` consistent with exercise, variant and level
   - a known `taskVersion`
   - outcome valid for `responseMode`
   - `accuracy` equals correct ÷ scored trials
   - primary metric present
   - `source` must be `"user"`, because demo fixtures never become stored data
2. **Exercise semantics.** For every exercise with a ported scorer (all 12, version 1):
   - params must match the level, variant and options, and the trial count must be right. `tests/test_configurations.py` checks every configuration the training screen can submit (117, exported by the frontend, defaults and the pattern-tones preference included)
   - every trial: `correct`, `outcome`, `rtMs` and `anticipation` must agree with the response, which must be a real response key (`scoring/common.py`, for both `choice` and `detection` trials). The frontend flags an anticipation from the raw RT and stores the RT rounded, so at exactly 150 ms either flag is accepted.
   - Stroop: `expected` is the ink colour, and the condition follows from word and ink
   - Flanker: `expected` is the target direction, and the condition, flanker count and spacing match the level. On the adaptive level, each 15-trial block's spacing step must follow the step rule (≥ 90 % → closer, < 75 % → wider), so a client cannot claim a harder spacing than it earned.
   - Go/No-Go: params match the level and the variant (`shapes` / `letters`). `expected` is `"go"` on go trials and `null` on no-go trials, and a press on no-go is always a false alarm. Each trial's `level` is the go probability × 100. The number of no-go trials matches the go probability, and a session never opens with a no-go. On the adaptive level, each 20-trial block's go probability must follow the rule: ≤ 10 % commissions → +5 %, ≥ 30 % → −5 %, kept within 60–90 %.
   - Task Switching:
     - `expected` follows from task and digit (parity: odd → left; magnitude: < 5 → left), and the `congruent` flag matches the digit
     - `first` / `repeat` / `switch` follows from the previous trial's task, across blocks too
     - the beginner level keeps the fixed AABB run order
     - on the adaptive level, each 16-trial block's cue interval (`level`, in ms) must follow the step rule (≥ 90 % → shorter, < 75 % → longer)
     - results migrated from schema v2, which carry congruency only in the label, are accepted
   - Sustained Attention (SART):
     - the 3 is the only no-go digit
     - each cycle of 9 trials contains every digit 1–9 exactly once (so exactly one no-go per cycle)
     - font scales come from the fixed set
     - the response window is digit time + mask time
     - there is no adaptive level
   - Visual Search:
     - `level` is the set size, and `expected` matches target present / absent
     - the session's mix of condition × set size × present / absent must equal the level's design exactly
     - on the adaptive level, each 8-trial block's set size must follow the step rule (≥ 90 % → +4 items, < 75 % → −4) and hold 4 present and 4 absent displays
     - results migrated from schema v2 are read from the label (`n=8;present`)
   - N-back:
     - each block is 20 + *n* trials, and its first *n* are unscored warm-up trials (`filler`)
     - exactly 6 targets per block
     - a target repeats the item from *n* back; a non-target never matches *n* back nor repeats the previous item
     - items stay within the variant's range (`position` 0–8, `symbol` 0–7)
     - on the adaptive level, *n* follows the rule after every block (≤ 2 errors on scored trials → n + 1, ≥ 6 → n − 1, minimum 1), and so do block lengths and the total trial count
   - Memory Grid and Sequence Recall (span tasks):
     - each trial's length follows the procedure: Kessels (two trials per length; stop after a pair with no correct trial or past the maximum length) or, on the adaptive level, the 1-up/1-down staircase of 14 trials (lengths 2 to the maximum)
     - the session must be complete: no trial after the procedure ended, none missing
     - items are within the grid or symbol pool, never the same twice in a row, and distinct where the length allows; `expected` is the items forward, reversed (`reverse` variant) or in any order (`pattern` variant)
     - the response is exactly *length* taps, never the same cell twice in the pattern variant; `correct` follows
     - Memory Grid timing follows the `speed` option, with JavaScript rounding
   - Symbol Matching:
     - each "different" pair differs in exactly one way: one glyph's shape, one glyph's tone, or two unequal glyphs swapped; the kind must be allowed at the level (and `shapeOnly` excludes tone)
     - on the adaptive level the string length follows the rule per 10-trial block (≥ 90 % → +1, < 80 % → −1, 1–4)
     - every trial has a response (there is no response window), and the response times plus intervals must fit within the 60 s session
   - Rule Shift:
     - the rule is replayed from the earlier answers: every card's rule, previous rule, `expected`, condition and block must match it
     - colour, shape and count point to three different reference cards
     - the session ends exactly after `maxTrials` cards or `maxCategories` completed rules
   - Pattern Recognition:
     - the number of rules per item is the level's, or on the adaptive level follows the rule (two correct in a row → +1, an error → −1, 1–3); rules use different attributes
     - the answer index is within the options, and a missing response is a timeout (60 s window)
     - the matrix cells are not stored, so the drawing itself is not re-checked
   - Results migrated from schema v2 are accepted and verified for all of them; their structured data is read from the label as the device's own migration left it (`tests/test_migrated_v2.py`).
   - Contradictions return **400**.
3. **Re-scoring.** The server recomputes every metric with an exact port of the frontend scoring (JavaScript `Math.round` semantics) and records `validation.status`:

| Status | Meaning |
| --- | --- |
| `verified` | The server's metrics equal the client's. |
| `mismatch` | The trials are consistent but the metrics differ. The result is stored with both `metrics` (client) and `server_metrics`, and the differences are listed in `validation.notes`. |
| `unverified` | No server scorer exists for this exercise and version yet. The server makes no claim about the metrics. |

The result and all of its trials are written in one transaction, with the trials bulk-inserted.

### Golden fixtures

One file per ported exercise in `tests/fixtures/`, produced by the frontend's own engine:

| File | Sessions |
| --- | --- |
| `stroop_golden.json` | 24: 4 levels × untimed/timed × 3 seeds |
| `flanker_golden.json` | 18: 4 levels × 3 seeds, plus 6 adaptive runs by "skilled" and "fading" simulated participants, so the spacing step moves up and back down |
| `go-no-go_golden.json` | 30: 2 variants × 4 levels × 3 seeds, plus 6 adaptive skilled/fading runs, covering hits, misses, false alarms and correct rejections |
| `sustained-attention_golden.json` | 15: 3 levels × 3 seeds, plus 6 "fading" runs with enough commission errors for the conditional `preErrorRt` / `preCorrectRt` metrics |
| `visual-search_golden.json` | 21: 4 levels × 3 seeds, plus 9 adaptive skilled / fading / late-fading runs; all three primary-metric branches (`slopeFeature`, `slopeConjunction`, `rtPresent`) occur |
| `n-back_golden.json` | 33: 2 variants × 4 levels × 3 seeds, plus 9 adaptive skilled / fading / late-fading runs (n rises to 4 and also falls back) |
| `task-switching_golden.json` | 21: 4 levels × 3 seeds, plus 9 adaptive runs (skilled, fading, and a "late-fading" profile so the cue interval also lengthens again) |
| `memory-grid_golden.json` | 69: 3 variants × 4 levels, the slow and fast speeds at every level, adaptive skilled / fading runs (the staircase moves both ways and stops at the maximum) and "poor" runs that end after the first pair |
| `sequence-recall_golden.json` | 33: 4 levels × colours / patterns, plus adaptive skilled / fading and "poor" runs |
| `symbol-matching_golden.json` | 45: 4 levels × (default, shape only, patterns), plus adaptive skilled / fading / late-fading runs; all kinds of difference, the session cut at 60 s like the runner |
| `rule-shift_golden.json` | 27: 3 levels × colours / patterns, plus runs that complete every rule, perseverate, or never complete one |
| `pattern-recognition_golden.json` | 33: 4 levels × colours / patterns, plus adaptive skilled / fading / late-fading runs; timeouts and every rule count |

Every file includes errors. All timed tasks include anticipations and missing responses; the span tasks have neither (a whole sequence is one answer), and untimed tasks always record a response. `*_from_v2.json` hold one result per configuration of the five newest scorers as migrated from schema v2 by the frontend, and `configurations.json` every configuration the training screen can submit. Sums run left to right (`js_sum`), because Python's `sum()` uses compensated summation since 3.12 and could differ from JavaScript in the last bit, for example in `sdGoRt`. The backend must reproduce every metric exactly, and `tests/test_scoring.py` fails if a registered scorer has no fixture file (or the reverse). To regenerate, run this from the frontend repository:

```bash
EXPORT_GOLDEN=../neurofocus-backend/tests/fixtures npx vitest run tests/export-golden-fixtures.test.ts
```

Without `EXPORT_GOLDEN`, that test is skipped.

## Data model

| App | Model | Notes |
| --- | --- | --- |
| accounts | `User` | UUID primary key, email login. |
| accounts | `Profile` | Name, goals, onboarding, timezone, `staff_note` (never exposed through the API), and a mirror of the latest consent decision (`research_consent`, `_at`, `_version`). |
| accounts | `ConsentDocument` | Versioned consent text in Montenegrin. Exactly one is current. Never deleted; only editable until someone has decided on it. |
| accounts | `ConsentEvent` | Append-only history: granted, withdrawn or `legacy_unconfirmed`, with version, time and source (app, admin, migration). |
| accounts | `Preferences` | |
| exercises | `ExerciseDefinition` | Seeded. |
| exercises | `ExerciseTaskVersion` | `server_scoring` flag. |
| exercises | `ExerciseConfiguration` | Unique `config_key`. |
| exercises | `ExerciseResult` | Client UUID primary key, `metrics` and `server_metrics`, `validation_status`, `payload_sha256`, indexes on user/exercise/time and user/config/version. |
| exercises | `ExerciseTrial` | One row per `TrialRecord`, unique on `(result, index)`. |
| exercises | `ProgramRun` | |
| analytics | `FocusSession` | |
| analytics | `DistractionEvent` | FK to its focus session for interruptions. |

Every API queryset filters on `request.user`.

## Synthetic demo dataset

For demonstrations and screenshots only: 50 **synthetic** accounts (`demo-NN@demo.neurofocus.test`, named "Demo NN", with a staff note saying so) with exercise results, focus sessions and distractions over four weeks.

- **Generation.** The frontend's `tests/export-demo-dataset.test.ts` generates every session with the app's own exercise engines; only the answers are simulated.
- **Loading.** `seed_demo` sends every result through the same validation and server re-scoring as the API.
- **Sign-in.** Demo accounts can sign in only when `DEMO_PASSWORD` is set while loading.
- **Removal.** `--remove` deletes only accounts on the demo domain.

```bash
.venv/bin/python manage.py seed_demo --file var/demo/demo_dataset.json --reset
.venv/bin/python manage.py seed_demo --remove
```

## Admin and roles

- **Dashboard (`/admin/?range=7|14|30`).** Registered, active and new users; results in the period and in total; results per exercise (chart and table) and the most used exercise; verification statuses; focus statistics (sessions, hours, average length, share completed, interruptions per session); programme runs started, completed and abandoned, with completion rate; and a daily activity chart. The numbers come from `apps/analytics/dashboard.py:admin_stats()`, which is covered by tests. The charts pass explicit Chart.js options; Unfold's defaults drew 4 px overlapping bars without a legend.
- **Language.** The admin is in Montenegrin, including Unfold's own strings (`locale/sr_Latn`, which Unfold does not ship). Exercises are shown by name, not ID.
- **Research card.** The dashboard shows the current consent version, users with valid consent, and users whose consent was for an older version.
- **Filters.** Results filter by user (autocomplete), exercise, difficulty, task version, verification status, valid research consent and date. Focus sessions and distractions filter by user, type and date.
- **Research exports (CSV).**
  - Available for results, trials, focus sessions and distractions.
  - Include **only users with valid consent to the current text version**, identified by an HMAC participant code (`p-…`). Withdrawn, missing or outdated consent is excluded.
  - Never contain emails, names, notes or focus goals.
  - A banner above each exportable list says how many of the listed records are eligible and how many would be left out.
  - The `X-Excluded-Without-Consent` header and a `-izostavljeno-N` filename suffix report what was left out.
  - What pseudonymisation does and does not protect: [docs/RESEARCH_EXPORTS.md](docs/RESEARCH_EXPORTS.md).

Sign in at `/admin/` or `/admin/login/`. Both land on the Unfold dashboard (`LOGIN_REDIRECT_URL = "admin:index"`).

- **Dashboard.** User count, new registrations, active users in the last 7 days, results and focus sessions, a 14-day activity chart, validation status counts, results per exercise, and recent registrations.
- **Results.** Filters by exercise, level, task version, validation status and date range, plus a date hierarchy and search.
- **Read-only data.** Results, trials, focus sessions and distractions are read-only in the admin.

Roles are created on every `migrate`:

| Role | Can see | Cannot see |
| --- | --- | --- |
| **Istraživač** | Results and trials (`view_trial_details`), CSV export (`export_results`; participant codes, never emails), focus sessions and distractions, consent texts | Notes, profiles, individual consent histories |
| **Podrška** | Users, profiles and preferences, for account help; current consent status (read-only) | Behavioural data, consent history (`view_consentevent`, granted per person) |

Consent is never changed in the admin. Only the user can grant or withdraw it. New consent texts are published by superusers.

Sensitive data is gated separately:
- **`accounts.view_sensitive_notes`** is granted per person. It reveals profile `staff_note`, distraction notes and free-text focus goals.
- **Trial details** (the inline and the request context) need `view_trial_details`.

## Remaining tasks

The frontend is wired up: HTTP repository, account screen, opt-in upload of local records, offline outbox, light start via `me/state/`, server analytics on Insights and verification on result screens. See the frontend README, "Accounts and sync".

1. **Results from phase 1.** Results recorded before trial-level storage (frontend config key `<id>|legacy|v1|-`, no trials) are rejected by the configuration check and stay on the device. They predate accounts, so no pilot user has them.
2. **New task versions.** All 12 version-1 scorers are ported. When an exercise's generation or scoring changes, it gets a new `taskVersion`; until its scorer is ported, its results are stored as `unverified`. For each new version:
   - add it to `SPECS` in the frontend fixture exporter (plus adaptive profiles if its adaptive rule needs them)
   - add a scoring module with `LEVEL_PARAMS`, `check_params`, `check_trials` and `score`
   - register it in `apps/exercises/scoring/__init__.py`
   - flip `server_scoring` in a data migration
   - make its golden tests pass
   - then submit one real session from the UI: simulated fixtures use whole-millisecond RTs, real runs do not
3. **Production.**
   - Prepared, not deployed: settings, gunicorn, nginx, systemd units and `scripts/backup.sh` (see docs/DEPLOYMENT.md). Still to choose: host, domain, SMTP provider, and off-site backup storage.
4. **Research governance.**
   - Versioned consent and consent-gated pseudonymised exports are done. The consent text should be reviewed by whoever is responsible for the research (ethics approval, data controller).
   - A data-retention policy.
