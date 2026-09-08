-- 005_curator_quests.sql
-- Run after 001-004.

create table if not exists curator_quests (
    id uuid primary key default gen_random_uuid(),

    user_id uuid not null references auth.users(id) on delete cascade,
    place_id uuid not null references curated_places(id),

    riddle text not null,

    issued_at timestamptz not null default now(),
    expires_at timestamptz not null,

    status text not null default 'active'
        check (status in ('active', 'completed', 'expired')),

    completed_at timestamptz
);

create index if not exists curator_quests_user_idx
    on curator_quests(user_id, issued_at desc);

-- Prevents a user from having two active curator quests at once. Doesn't
-- by itself enforce the weekly cadence — that's a deliberate app-level
-- check (see curator.py) based on issued_at, not a DB constraint, since
-- "approximately once per week" needs richer logic than a unique index.
create unique index if not exists curator_quests_one_active
    on curator_quests(user_id)
    where status = 'active';

-- Now that curator_quests exists, wire it up to memories per the original
-- placeholder comment in 001_daily_quests.sql.
alter table memories
    add column if not exists curator_quest_id uuid references curator_quests(id);

alter table curator_quests enable row level security;

create policy "Users can read their own curator quests"
    on curator_quests for select
    using (auth.uid() = user_id);
