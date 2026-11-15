# Research exports and consent

## Who is included

A user's records appear in a research export only while **all** of these hold:

1. a consent text is published as current (`ConsentDocument.is_current`);
2. the user explicitly agreed to **that** version, by confirming they read it on the account page or via `POST /api/v1/me/consent/`;
3. they have not withdrawn since.

A new consent version therefore excludes everyone until they confirm again. Nobody is enrolled automatically. Profiles that had the old pre-versioning flag set are kept in the history as `legacy_unconfirmed` and are **not** treated as consenting. Using NeuroFocus never depends on consent.

Every decision is stored in `ConsentEvent` as an append-only history: grant, withdrawal, version, time and source. Administrators with `view_profile` and `view_consentevent` can read it on the user and profile pages. Researchers see who is eligible only through the "Važeći pristanak" filter on results; they cannot open profiles or histories.

## What an export contains

- **Datasets:** results, trials, focus sessions and distractions, exported from the Unfold admin by staff with `export_results` (the Istraživač role). Trials also need `view_trial_details`.
- **Participant code:** `p-` followed by the first 12 hex characters of HMAC-SHA256(SECRET_KEY, user id). It is stable across exports, so one person's records can be linked to each other.
- **Never included:** email, name, personal notes, focus goals, account ID.
- **Excluded records:** the response header `X-Excluded-Without-Consent` and the list banner say how many selected records were left out for lack of valid consent.

## Privacy limitations

- **Pseudonymous, not anonymous:** anyone with the server's `SECRET_KEY` and database can map a participant code back to an account. Keep exports inside the research team.
- **Re-identification:** timestamps, daily patterns and device context can help identify a person when combined with other information. Share aggregates outside the team, not row-level data.
- **Withdrawal:** it stops future exports. Files exported earlier cannot be recalled by the system, so record where exports are stored and delete them according to the study protocol.
- **Rotating `SECRET_KEY`:** this changes every participant code, so earlier and later exports can no longer be linked to each other.
