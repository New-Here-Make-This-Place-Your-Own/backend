-- Shared generated content; user assignments remain separate snapshots.
create table if not exists place_riddles (
    place_id uuid primary key references curated_places(id) on delete cascade,
    riddle text not null check (length(trim(riddle)) > 0),
    source_references jsonb not null default '[]'::jsonb,
    model text,
    generated_at timestamptz not null default now()
);
-- Riddles and references disclose destinations: backend access only.
alter table place_riddles enable row level security;
revoke all on place_riddles from anon, authenticated;

-- Reuse existing work, preferring sourced riddles, then the newest assignment.
insert into place_riddles (place_id, riddle, source_references, generated_at)
select distinct on (place_id) place_id, riddle, source_references, issued_at
from curator_quests
where length(trim(riddle)) > 0
order by place_id, (source_references <> '[]'::jsonb) desc, issued_at desc, id
on conflict (place_id) do nothing;
