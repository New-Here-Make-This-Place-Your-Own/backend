-- Upgrade existing installations after 001-005; run as one transaction.
begin;
drop trigger if exists on_auth_user_created on auth.users;
drop function if exists public.handle_new_user();
alter table user_preferences rename to user_profiles;
alter table user_profiles add column timezone text not null default 'UTC';
drop index if exists user_daily_quests_one_per_day;
create unique index user_daily_quests_unique_assignment on user_daily_quests(user_id, quest_date, quest_id);
drop index if exists curator_quests_one_active;
alter table user_daily_quests drop constraint user_daily_quests_status_check;
alter table curator_quests drop constraint curator_quests_status_check;
update user_daily_quests set status = 'assigned' where status in ('active', 'expired');
update curator_quests set status = 'assigned' where status in ('active', 'expired');
alter table user_daily_quests alter column status set default 'assigned';
alter table curator_quests alter column status set default 'assigned';
alter table user_daily_quests add check (status in ('assigned', 'completed'));
alter table curator_quests add check (status in ('assigned', 'completed'));
-- NOT VALID preserves legacy invalid rows but enforces the invariant on new writes.
alter table memories add constraint memories_exactly_one_quest
    check (num_nonnulls(daily_quest_id, curator_quest_id) = 1) not valid;
alter table memories add constraint memories_coordinates
    check (latitude between -90 and 90 and longitude between -180 and 180) not valid;
alter table curated_places add column address text, add column facts jsonb not null default '{}';
alter table curated_places drop constraint curated_places_source_external_id_key;
alter table curated_places add unique(city_id, source, external_id);
create index cities_normalized_identity on cities(lower(name), lower(country));
commit;
