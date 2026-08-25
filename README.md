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

## Onboarding → city resolution → POI discovery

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
