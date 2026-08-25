-- 003_cities_and_onboarding.sql
-- Run after 001 and 002.

create extension if not exists postgis;

-- 1. Onboarding collects profile info alongside preferences in one flow,
--    so it lives on the same table rather than a separate profiles table.
alter table user_preferences
    add column if not exists first_name text,
    add column if not exists last_name text,
    add column if not exists date_of_birth date;

-- 2. Cities are a persistent, shared resource — one row per city, reused
--    across every user who lives there.
create table if not exists cities (
    id uuid primary key default gen_random_uuid(),

    name text not null,
    country text not null,

    latitude double precision not null,
    longitude double precision not null,
    location geography(Point, 4326) not null,

    status text not null default 'initializing'
        check (status in ('initializing', 'ready', 'failed')),

    created_at timestamptz not null default now()
);

create index if not exists cities_location_idx
    on cities using gist(location);

-- Now that cities exists, point user_preferences.city_id at it for real.
alter table user_preferences
    add constraint user_preferences_city_id_fkey
    foreign key (city_id) references cities(id);

-- 3. The persistent POI dataset per city. Populated once via the Places
--    provider, then reused by every user in that city — never
--    re-queried per curator quest request.
create table if not exists curated_places (
    id uuid primary key default gen_random_uuid(),

    city_id uuid not null references cities(id) on delete cascade,

    external_id text not null,
    source text not null,

    name text not null,
    description text,
    category text,

    latitude double precision not null,
    longitude double precision not null,
    location geography(Point, 4326) not null,

    active boolean not null default true,

    created_at timestamptz not null default now(),

    unique(source, external_id)
);

create index if not exists curated_places_location_idx
    on curated_places using gist(location);

create index if not exists curated_places_city_idx
    on curated_places(city_id);

-- 4. Tracks which POIs a user has already completed a curator quest at,
--    so they're excluded from future selection. Not a personalization
--    model — just "has this user already done this place."
create table if not exists user_place_visits (
    id uuid primary key default gen_random_uuid(),

    user_id uuid not null references auth.users(id) on delete cascade,
    place_id uuid not null references curated_places(id) on delete cascade,

    visited_at timestamptz not null default now(),

    latitude double precision,
    longitude double precision,

    unique(user_id, place_id)
);

alter table cities enable row level security;
alter table curated_places enable row level security;
alter table user_place_visits enable row level security;

-- Cities and curated_places are shared, read-only data from the client's
-- perspective — any authenticated user can read them.
create policy "Authenticated users can read cities"
    on cities for select
    using (auth.role() = 'authenticated');

create policy "Authenticated users can read curated places"
    on curated_places for select
    using (auth.role() = 'authenticated');

create policy "Users can read their own place visits"
    on user_place_visits for select
    using (auth.uid() = user_id);
