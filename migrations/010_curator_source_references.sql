-- Preserve research provenance without retaining provider page bodies or Google details.
alter table curator_quests add column if not exists source_references jsonb not null default '[]'::jsonb;
-- Sources can reveal the answer; keep them out of the active-riddle API response.
