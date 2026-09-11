-- Existing memories remain private. Public access is via an anonymous API projection.
alter table memories add column if not exists is_ghost boolean not null default false;
create index if not exists memories_ghost_created_idx on memories(created_at desc, id) where is_ghost;
-- Keep the existing owner-only SELECT policy; never expose user_id/photo_path publicly.
