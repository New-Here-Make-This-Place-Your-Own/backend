# New Here — Backend (V1 slice: daily quests)

This is the smallest end-to-end slice: auth → fetch today's 2 quests →
persist the assignment → complete a quest → memory created. Curator quests,
POI discovery, and OpenRouter integration come next, on top of this
skeleton.

## 1. Set up the database

Run the two files in `migrations/` against your Supabase project's
Postgres database, in order:

- Supabase Dashboard → SQL Editor → paste and run `001_daily_quests.sql`
- Then paste and run `002_seed_quests.sql` (gives you 10 test quests so the
  endpoint returns something immediately)

## 2. Configure environment variables

```bash
cp .env.example .env
```

Fill in:
- `DATABASE_URL` — Supabase Dashboard → Project Settings → Database →
  Connection string (URI). Use the pooled connection string if deploying
  somewhere serverless; direct connection is fine for local dev.
- `SUPABASE_JWT_SECRET` — Project Settings → API → JWT Secret. This is what
  lets FastAPI verify tokens locally with no call back to Supabase.

## 3. Install and run

```bash
python -m venv venv
source venv/bin/activate  # on Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Server runs at `http://localhost:8000`. Check `http://localhost:8000/health`
to confirm it's up.

## 4. Test it

You need a real Supabase session JWT to call the protected route. Easiest
way: log in through your Expo app (once it points at this backend) and
grab the access token from the Supabase client session, or sign in via the
Supabase JS client in a quick script and copy `session.access_token`.

```bash
curl http://localhost:8000/api/v1/quests/daily \
  -H "Authorization: Bearer <SUPABASE_ACCESS_TOKEN>"
```

First call for a user on a given day: selects 2 quests, persists them,
returns them. Every call after that for the same `quest_date`: returns the
same 2, doesn't re-roll.

Complete one:

```bash
curl -X POST http://localhost:8000/api/v1/quests/daily/<quest_id>/complete \
  -H "Authorization: Bearer <SUPABASE_ACCESS_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"photo_path": "test/photo.jpg", "caption": "testing"}'
```

`quest_id` here is the `id` field from the `user_daily_quests` row returned
by `/quests/daily` (not the `daily_quests.id` — this matters, since a
completed quest ties to the specific assignment, not the library entry).

## Onboarding → city resolution → POI discovery (this slice)

Run migration `003_cities_and_onboarding.sql` after 001 and 002.

```bash
curl -X POST http://localhost:8000/api/v1/users/onboarding \
  -H "Authorization: Bearer <SUPABASE_ACCESS_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{
    "first_name": "Alison",
    "last_name": "Test",
    "date_of_birth": "2000-01-01",
    "place_query": "Port Louis, Mauritius",
    "interests": ["nature", "art"]
  }'
```

This does four things in one call:
1. Geocodes `place_query` via Nominatim (free, OSM-based).
2. Finds an existing city within 15km, or creates a new one.
3. Upserts profile + preferences onto `user_preferences`.
4. If the city is new, kicks off POI discovery as a background task
   (Overpass API, ~60km radius, up to ~100 named POIs) — the response
   returns immediately with `city_status: "initializing"`; the client
   should poll `GET /cities/{city_id}` (or later, watch it via Supabase
   Realtime) until it flips to `"ready"`.

Note the Nominatim usage policy requires a real contact email in the
User-Agent header — update the placeholder in
`app/clients/geocoding.py` before this goes anywhere near production
traffic.

## Email confirmation + auto-created profile (this slice)

Run migration `004_auto_create_profile.sql` after 001-003.

Two dashboard settings to flip alongside this migration — no code, but the
flow silently breaks without them:

1. **Supabase Dashboard → Authentication → Providers → Email → enable
   "Confirm email".** This is what actually requires users to verify
   their address before a session (and therefore a JWT) is issued. Without
   it, `signUp()` returns a session immediately and this whole flow is
   moot.
2. **Supabase Dashboard → Authentication → URL Configuration → Redirect
   URLs → add `newhere://**`.** This allowlists your app's custom scheme
   so the confirmation email's link is permitted to redirect back into the
   app. Needed for the client-side deep-link handling (next piece — ask
   whenever you're ready to build the "check your email" screen + PKCE
   code exchange).

With both set: `signUp()` returns `session: null` until the user taps the
confirmation link, at which point they land back in the app with a real
session — and thanks to the trigger, `user_preferences` already has a row
waiting for them, so `/users/onboarding`'s existing upsert just fills it
in rather than needing to create it from scratch.

## Curator quests (this slice)

Run migration `005_curator_quests.sql` after 001-004. Add `OPENROUTER_API_KEY`
to your `.env` (get one at openrouter.ai — pay-as-you-go, no subscription).

```bash
curl http://localhost:8000/api/v1/quests/curator \
  -H "Authorization: Bearer <SUPABASE_ACCESS_TOKEN>"
```

Response shapes:
- `{"quest": {...}, "reason": null, "next_available_at": null}` — active
  quest exists (or one was just issued).
- `{"quest": null, "reason": "no_city", ...}` — user hasn't completed
  onboarding yet.
- `{"quest": null, "reason": "city_not_ready", ...}` — POI discovery still
  running for their city.
- `{"quest": null, "reason": "no_eligible_places", ...}` — user has
  visited every POI in their city's dataset.
- `{"quest": null, "reason": "not_yet", "next_available_at": "..."}` —
  weekly cooldown hasn't elapsed since their last quest.

Completing one requires being within 250m of the target POI (checked via
PostGIS `ST_Distance` server-side — the client just sends its current
coordinates, it never learns the target location directly except through
the riddle):

```bash
curl -X POST http://localhost:8000/api/v1/quests/curator/<quest_id>/complete \
  -H "Authorization: Bearer <SUPABASE_ACCESS_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"photo_path": "test/photo.jpg", "caption": "found it", "latitude": -20.16, "longitude": 57.50}'
```

Selection logic is deterministic (no AI, no scoring) — the LLM is only
ever invoked once a specific POI has already been chosen, and it's told
to phrase a riddle using *only* the facts it's given, never to suggest or
invent a location. If you want quest variety across repeated tests rather
than the same POI every time, swap the deterministic `sorted(...)[0]` pick
in `services/curator.py` for `random.choice(pool)`.

## What's deliberately not here yet

- No `curator_quests` table or riddle generation (OpenRouter) — next slice,
  once curated_places is populating reliably.
- No grid-based POI collection — a single-radius Overpass query is used
  for now, per the spec's guidance not to add grid complexity until you
  know the provider needs it for coverage.
- No deployment config (Dockerfile / Fly.io / Railway) yet — this runs
  locally for now, deploy story comes once there's more to deploy.

## Connecting from Expo

Point your Supabase client's existing session at this API for authenticated
calls — pass `session.access_token` as a Bearer token on every request to
`/api/v1/*`. The mobile app should never call OpenRouter or a Places API
directly, per the architecture — it only ever talks to this backend.
