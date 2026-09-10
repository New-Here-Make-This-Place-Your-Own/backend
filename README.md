# New Here backend

FastAPI + Supabase Postgres/PostGIS. Supabase handles authentication; the API validates access tokens with Supabase Auth, including checking deleted users. Onboarding creates a `user_profiles` row and resolves a canonical city through Photon. Background POI discovery persists a shared pool for curator quests; OpenRouter generates riddles only from supplied facts.

## Setup

Use Python 3.11 or newer. Install `pip install -r requirements.txt`, copy `.env.example` to `.env`, and configure database, Supabase URL/public key and OpenRouter credentials. Run `uvicorn app.main:app --reload`. Interactive API documentation is at `/docs`; health is at `/health`.

Run SQL migrations in numeric order, 001 through 006, against Supabase. For an existing installation with 001–005 applied, apply only `006_lifecycle_and_profiles.sql` before deploying this code. Historical migrations deliberately retain their original table names; 006 renames the table and removes the signup trigger without deleting profiles or assignments. The new memory checks enforce new writes while allowing legacy invalid rows to be audited and repaired before `VALIDATE CONSTRAINT`.

## API

All endpoints below use `/api/v1` and require `Authorization: Bearer <Supabase access token>`.

- `GET /places/search?q=Port Louis`: Photon city typeahead.
- `POST /users/onboarding`: create/update the application profile after authentication.
- `GET /cities/{city_id}`: discovery status (`initializing`, `ready`, `failed`). Re-onboarding retries failed discovery.
- `GET /quests/daily`: up to two unique assignments per logical day; no client-controlled date.
- `POST /quests/daily/{assignment_id}/complete`: save photo, caption and pin.
- `GET /quests/curator`: current weekly quest or an availability reason.
- `POST /quests/curator/{assignment_id}/complete`: verify the pin within 250 m and save a memory.
- `GET /quests/past?limit=50&offset=0`: expired feed entries, including unfinished quests that remain completable.

Example onboarding body:

```json
{
  "first_name": "Alex",
  "last_name": "Smith",
  "date_of_birth": "2000-01-01",
  "place_name": "Port Louis",
  "place_country": "Mauritius",
  "latitude": -20.16,
  "longitude": 57.50,
  "timezone": "Indian/Mauritius",
  "interests": ["museum", "park"]
}
```

Omit both place fields for GPS reverse geocoding. Coordinates are validated, but the canonical city center comes from Photon rather than the supplied pin. City reuse requires normalized name, country and spatial proximity; transactional locks serialize creation of matching names.

Both completion endpoints require:

```json
{"photo_path": "user/photo.jpg", "caption": "Found it", "latitude": -20.16, "longitude": 57.50}
```

## Quest behavior

Profiles store a validated IANA timezone (UTC default for legacy profiles). Daily periods begin at 08:00 in that timezone, including daylight-saving changes. Every previously assigned daily quest is excluded. A depleted library returns one or zero quests; an incomplete existing pair can be filled when content is available. Issuance is atomic and serialized per user.

Curator issuance is limited to one per rolling seven days from the last issuance, even after early completion. Old uncompleted assignments no longer block new quests and their destinations are excluded from selection. `assigned` and `completed` are the only statuses; expiration controls feed placement, never completion eligibility. Row locks prevent duplicate completion memories.

## POI providers and factual grounding

Set `PLACES_PROVIDER=overpass` (default) or `google` with `GOOGLE_PLACES_API_KEY`. Both implement the `PlacesClient` protocol. Overpass searches 60 km; Google Nearby Search uses its 50 km maximum and five category requests with up to 20 results each, so neither guarantees 100 unique places. See the [Google Nearby Search documentation](https://developers.google.com/maps/documentation/places/web-service/nearby-search).

Address, description and selected historical/architectural/operator tags are persisted. Curator selection requires a description or an address plus additional facts, and never asks the LLM to create distinguishing clues from category alone. Sparse datasets return `no_eligible_places`. Existing POIs need repopulation to acquire new facts; this migration does not invent or fetch missing data. Existing city centers are not retroactively moved.

## Verification

Run `python -m unittest discover -s tests -v`. Unit tests use mocked database/provider boundaries; a real Supabase/PostGIS migration and end-to-end smoke test are still required before deployment.

Frontend photo uploads require migration 007, which creates the private `quest-photos` Supabase Storage bucket and per-user policies. Set `CORS_ORIGINS` to a JSON array of Expo web origins; native clients do not use CORS.

Authentication uses `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` from the same project as the frontend. `SUPABASE_JWT_SECRET` is no longer required. Auth-service outages return 503 rather than signing users out.
