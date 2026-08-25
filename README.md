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

## What's deliberately not here yet

- No `cities` / `curated_places` / `curator_quests` tables — next slice.
- No `POST /users/me/preferences` endpoint yet — `user_preferences` rows
  need to exist for preference-matching to do anything; until that route
  exists, insert a test row manually to see preferred-category selection
  in action:

  ```sql
  insert into user_preferences (user_id, interests)
  values ('<your-user-id>', array['nature', 'art']);
  ```

- No deployment config (Dockerfile / Fly.io / Railway) yet — this runs
  locally for now, deploy story comes once there's more to deploy.

## Connecting from Expo

Point your Supabase client's existing session at this API for authenticated
calls — pass `session.access_token` as a Bearer token on every request to
`/api/v1/*`. The mobile app should never call OpenRouter or a Places API
directly, per the architecture — it only ever talks to this backend.
