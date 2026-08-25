-- 001_daily_quests.sql
-- Run this against your Supabase Postgres database (SQL Editor, or via
-- `supabase db push` if you're using the Supabase CLI migration workflow).

create extension if not exists pgcrypto; -- for gen_random_uuid()

-- 1. The pre-generated quest library (content, not per-user data)
create table if not exists daily_quests (
    id uuid primary key default gen_random_uuid(),

    prompt text not null,
    category text not null,

    active boolean not null default true,

    created_at timestamptz not null default now()
);

-- 2. Onboarding preferences — the only personalization signal in V1
create table if not exists user_preferences (
    user_id uuid primary key references auth.users(id) on delete cascade,

    city_id uuid, -- references cities(id) once the cities table exists

    interests text[] not null default '{}',

    updated_at timestamptz not null default now()
);

-- 3. Per-user daily assignments. quest_date is computed by the app off the
--    user's local 08:00 refresh boundary — NOT derived from issued_at,
--    since issued_at is a timestamp and timezone math on it is unreliable.
create table if not exists user_daily_quests (
    id uuid primary key default gen_random_uuid(),

    user_id uuid not null references auth.users(id) on delete cascade,
    quest_id uuid not null references daily_quests(id),

    quest_date date not null,

    issued_at timestamptz not null default now(),
    expires_at timestamptz not null,

    status text not null default 'active'
        check (status in ('active', 'completed', 'expired')),

    completed_at timestamptz
);

-- The lock: prevents two quests being issued twice for the same user on the
-- same day under concurrent requests. Second insert fails; the app catches
-- the UniqueViolationError and re-fetches the row that won.
create unique index if not exists user_daily_quests_one_per_day
    on user_daily_quests(user_id, quest_date);

create index if not exists user_daily_quests_user_status_idx
    on user_daily_quests(user_id, status);

-- 4. Memories — the long-term asset. curator_quest_id will be added in a
--    later migration once curator_quests exists.
create table if not exists memories (
    id uuid primary key default gen_random_uuid(),

    user_id uuid not null references auth.users(id) on delete cascade,

    daily_quest_id uuid references user_daily_quests(id),

    photo_path text not null,
    caption text,

    latitude double precision,
    longitude double precision,

    created_at timestamptz not null default now()
);

-- Row Level Security — since FastAPI connects with a service-level
-- Postgres connection (not the Supabase client library), RLS doesn't
-- apply to these queries. Enabling it here is still worth doing as a
-- safety net in case anything ever queries these tables directly via
-- the Supabase client/REST API with a user's JWT.
alter table user_preferences enable row level security;
alter table user_daily_quests enable row level security;
alter table memories enable row level security;

create policy "Users can read their own preferences"
    on user_preferences for select
    using (auth.uid() = user_id);

create policy "Users can read their own daily quests"
    on user_daily_quests for select
    using (auth.uid() = user_id);

create policy "Users can read their own memories"
    on memories for select
    using (auth.uid() = user_id);
