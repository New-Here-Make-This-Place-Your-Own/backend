# New Here backend

FastAPI + Supabase Postgres/PostGIS. Supabase handles authentication; the API validates access tokens with Supabase Auth, including checking deleted users. Onboarding creates a `user_profiles` row and resolves a canonical city through Photon. Background POI discovery persists a shared pool for curator quests; OpenRouter generates riddles only from supplied facts.

## Setup

Use Python 3.11 or newer. Install `pip install -r requirements.txt`, copy `.env.example` to `.env`, and configure database, Supabase URL/public key and OpenRouter credentials. Run `uvicorn app.main:app --reload`. Interactive API documentation is at `/docs`; health is at `/health`.

Run SQL migrations in numeric order, 001 through 006, against Supabase. For an existing installation with 001–005 applied, apply only `006_lifecycle_and_profiles.sql` before deploying this code. Historical migrations deliberately retain their original table names; 006 renames the table and removes the signup trigger without deleting profiles or assignments. The new memory checks enforce new writes while allowing legacy invalid rows to be audited and repaired before `VALIDATE CONSTRAINT`.

## API

All endpoints below use `/api/v1` and require `Authorization: Bearer <Supabase access token>`.

- `GET /places/search?q=Port Louis`: Photon city typeahead.
- `POST /users/onboarding`: create/update the application profile after authentication.
- `GET /cities/{city_id}`: discovery status (`initializing`, `ready`, `failed`) and the city centre (`latitude`, `longitude`). Re-onboarding retries failed discovery.
- `GET /quests/daily`: up to two unique assignments per logical day; no client-controlled date.
- `POST /quests/daily/{assignment_id}/complete`: save photo, caption and pin.
- `GET /quests/curator?latitude=&longitude=`: current weekly quest or an availability reason. The quest carries `hints` that unlock over its week: a place-type hint after 1 day, a direction from the city centre after 3 days, and a banded hot/cold distance after 5 days (only when the optional position is sent). Hints never include the place name or coordinates.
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

City-name search falls back to Open-Meteo/GeoNames when Photon fails; failed Photon searches pause for five minutes. GPS reverse lookup still uses Photon and returns a readable 503 asking for city-name search if unavailable. Set `PHOTON_BASE_URL` for a private Photon instance. Open-Meteo public API is used for development/non-commercial requests; review its [geocoding API documentation](https://open-meteo.com/en/docs/geocoding-api) before commercial deployment.

Onboarding reuses exact server-verified city selections for 15 minutes, avoiding a second geocoder request after typeahead selection. The bounded cache is per worker and resets on restart; a missing or expired selection is revalidated with the provider.

Overpass requests identify New Here and send raw query bodies with explicit JSON response headers. Users can retry a failed city through `POST /api/v1/cities/{city_id}/retry-discovery`; only their profile city is eligible, and simultaneous retries enqueue one job. The frontend exposes this on the curator card.


### Google city discovery

Set `PLACES_PROVIDER=google` and the server-only `GOOGLE_PLACES_API_KEY`.
Enable Places API (New) and allow the backend's public IP for a restricted key.
Apply `009_google_place_references.sql` before using Google discovery.
Discovery makes six category-group searches (20 results each, deduplicated and
trimmed to 100) within a default 25 km radius (`POI_SEARCH_RADIUS_M`, maximum 50 km). The city catalogue
stores Google IDs and the app's search groups, not Google names/descriptions or
fake coordinates. New users reuse that catalogue. Curator selection excludes
previously assigned/visited IDs, ranks by interests, and fetches fresh details
for at most nine candidates (three concurrent requests per batch). Closed places and candidates without a usable type/address or three verified source excerpts are skipped.
Fresh structured place fields are passed as JSON to the riddle model; editorial
summaries are neither required nor rewritten. Empty, overlong, and name-revealing
riddles are rejected before insertion. API failures return a retryable 503. Discovery refreshes
deactivate stale rows only after successful discovery, preserving quest history.
Google fields may be missing; parking information is not driving-route verification.
Google-sourced content requires appropriate Google Maps attribution in any future
place-detail UI. See https://developers.google.com/maps/documentation/places/web-service/policies.


### Sourced place enrichment

Enrichment uses Wikidata and Wikipedia directly, without LLM web search. A SPARQL
`wikibase:around` query finds at most 50 entities within `WIKIDATA_MATCH_RADIUS_M`
(100 metres by default, configurable from 50–100). English/French labels and aliases
are compared with Google's display name. Similarity must reach 0.8; candidates within
0.05 of the best score are considered ambiguous and skipped. Distance alone never
selects an entity. This radius checks identity, not whether a quest is walkable.

The matched entity supplies inception/opening years, architects, architectural styles,
instance-of types, uses and heritage designations when available. Deprecated claims
are excluded, preferred ranks take precedence, and end-dated properties are labelled
former. Dates retain year precision; absent facts are not invented. Wikipedia prose
comes only from the matched entity's English or French sitelink, with its entity
backlink checked. Up to two introductory paragraphs (350 words) are passed onward.

Knowledge lookup is capped at 10 seconds (or a shorter configured enrichment timeout),
leaving room for Google Details inside the existing selection deadline.
Knowledge enrichment is optional. An unmatched place, ambiguous entity, provider error
or timeout falls back to current Google category/address/types. No minimum fact count
blocks ordinary cafés or other non-notable places. Google details and knowledge text
stay request-local; only source references are saved with a quest (migration 010).

`RIDDLE_MODEL` defaults to `openrouter/free` through OpenRouter. The writer receives the
combined place object without search tools. The default free router uses free model tokens.
Google Places billing still applies; knowledge lookup makes no paid API calls. Legacy
ENRICHMENT_MODEL and ENRICHMENT_SOURCE_DOMAINS values are accepted but unused.
OpenRouter credit availability and model rate limits apply. Source accuracy and riddle wording
still need review; licensing/attribution applies to future public source-text displays.

### Shared POI riddles

Apply `011_shared_place_riddles.sql` before running this backend version. It
backfills one riddle per catalogue POI from existing assignments, preferring a
sourced riddle and then the most recent. Existing assignments remain unchanged.
The backend-only `place_riddles` table stores generated text, model and provenance;
it contains no user identity or completion state. Cached candidates skip research
and LLM calls. User interest ranking, exclusions and weekly cooldown still apply.
A transaction-level POI advisory lock and a second cache lookup prevent concurrent
users from generating duplicate riddles. Failed generation writes no cache entry.
Each new assignment snapshots the shared text and sources. To refresh a stale
riddle, an administrator can delete its cache row; future issuance regenerates it
without changing any already-issued quest. Cache entries do not expire automatically.

### Row-level security and client permissions

Apply `012_rls_all_app_tables.sql` after migration 011. All nine application
 tables have RLS enabled. Authenticated clients can read their own profiles,
 daily assignments, curator assignments, memories and visits; cities are readable
 by authenticated clients. Anonymous clients have no direct app-table access.
 The quest catalogue, POI catalogue and shared riddle cache are backend-only.
 All client writes (including TRUNCATE) are revoked; mutations go through the
 authenticated backend. Existing Storage photo policies remain owner-scoped.
 New tables created by the migration role no longer receive automatic client grants;
 enable RLS and grant access explicitly in each new migration.

`public.spatial_ref_sys` is a PostGIS extension table owned by `supabase_admin`.
 The project's `postgres` role cannot revoke its owner-issued grants or manage its
 RLS. This migration does not change that table; Supabase administrator support is
 required to change its permissions. Supabase-managed auth/storage schemas are not
 rewritten by application migrations.

## Deploying to Render

`render.yaml` is a Render Blueprint for the API (free web service, Python 3.12 via
`.python-version`, health check at `/health`). In the Render Dashboard choose
**New → Blueprint**, select this repository and branch, and fill in the secrets it
asks for: `DATABASE_URL` (Supabase **Session pooler** URI, since Render can't reach
the IPv6-only direct host), `SUPABASE_PUBLISHABLE_KEY`, `OPENROUTER_API_KEY` and
`GOOGLE_PLACES_API_KEY`. A restricted Google key must allow Render's outbound IPs
(service → Connect → Outbound). Then set the frontend's
`EXPO_PUBLIC_API_BASE_URL` to the service's `https://….onrender.com` URL.
Free services sleep after 15 idle minutes; the first request afterwards can take
about a minute.

## Deploying to a VPS (Docker + Caddy)

The API runs in Docker behind [Caddy](https://caddyserver.com), which gets and
renews a Let's Encrypt certificate for your domain automatically. The database
stays on Supabase, so nothing is migrated.

Files: `Dockerfile` (API image), `compose.yaml` (API + Caddy),
`deploy/Caddyfile`, `deploy/setup-vps.sh` (one-time server setup) and
`.github/workflows/deploy.yml` (deploy on push to `main`).

**One-time server setup** (Ubuntu 22.04/24.04 or Debian 12, as root):

```bash
curl -fsSL https://raw.githubusercontent.com/New-Here-Make-This-Place-Your-Own/backend/main/deploy/setup-vps.sh | bash
```

This installs Docker, enables a firewall that allows only SSH, HTTP and HTTPS,
creates a `deploy` user and clones the repo to `/opt/new-here-api`.
If the repo is private, clone it yourself first (for example with a read-only
deploy key) and the script will reuse that checkout.

1. Point a DNS **A record** (e.g. `api.yourdomain.com`) at the VPS IP.
   No domain? `<ip-with-dashes>.sslip.io` (e.g. `203-0-113-7.sslip.io`) works too.
2. As `deploy`, create `/opt/new-here-api/.env` from `.env.example`, fill in the
   same secrets Render uses, set `API_DOMAIN`, and `chmod 600 .env`.
   Use the Supabase **Session pooler** URI for `DATABASE_URL`.
3. If nothing else on the server uses ports 80/443:
   `cd /opt/new-here-api && docker compose --profile proxy up -d --build`.
   If another Caddy already serves them (as on the current VPS), run only the API,
   `docker compose up -d --build api`, attach it to that Caddy's Docker network
   with an untracked `compose.override.yaml`, and add a site block there:
   `api.example.com { reverse_proxy <api-container>:8000 }`, then `caddy reload`.
4. `curl https://api.yourdomain.com/health` should return `{"status":"ok"}`.
   Logs: `docker compose logs -f api`.

If `GOOGLE_PLACES_API_KEY` is restricted by IP, add the VPS IP to it.

**Deploy on push.** On your computer, make a key just for GitHub Actions:
`ssh-keygen -t ed25519 -f gha_deploy -N ""`. Append `gha_deploy.pub` to
`/home/deploy/.ssh/authorized_keys` on the VPS, locked to the deploy script so the
key can do nothing else:
`command="/opt/new-here-api/deploy/remote-deploy.sh",restrict ssh-ed25519 AAAA… gha-deploy`. In GitHub → Settings → Secrets
and variables → Actions, add the secret `VPS_SSH_KEY` (contents of `gha_deploy`)
and the variable `VPS_HOST` (the server IP or hostname). Optional variables:
`VPS_USER` (default `deploy`) and `VPS_SSH_PORT` (default `22`). From then on
every push to `main` runs the tests, then `deploy/remote-deploy.sh` pulls,
rebuilds and restarts only the API container on the VPS and waits for it to report healthy. The workflow is skipped until
`VPS_HOST` is set.

**Frontend.** Set `EXPO_PUBLIC_API_BASE_URL=https://api.yourdomain.com` in the
frontend `.env` and rebuild the app; installed builds keep the old URL until
they are rebuilt, so keep Render running until no one uses the old build.
