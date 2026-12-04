-- Client roles receive only the privileges required by the app.
do $$
declare
    target text;
    existing record;
begin
    foreach target in array array['cities','curated_places','curator_quests','daily_quests','memories','place_riddles','user_daily_quests','user_place_visits','user_profiles'] loop
        execute format('alter table public.%I enable row level security', target);
        -- RLS does not cover TRUNCATE: revoke broad table privileges too.
        execute format('revoke all on public.%I from public, anon, authenticated', target);
        for existing in select policyname from pg_policies where schemaname='public' and tablename=target loop
            execute format('drop policy %I on public.%I', existing.policyname, target);
        end loop;
    end loop;
    foreach target in array array['user_profiles','user_daily_quests','curator_quests','memories','user_place_visits'] loop
        execute format('grant select on public.%I to authenticated', target);
        execute format('create policy owner_read on public.%I for select to authenticated using ((select auth.uid()) = user_id)', target);
    end loop;
end $$;
grant select on public.cities to authenticated;
create policy authenticated_read on public.cities for select to authenticated using (true);
-- Catalogues and shared riddles stay backend-only with no client policies.
-- spatial_ref_sys belongs to supabase_admin, not this migration role.
-- Its extension-managed permissions require Supabase administrator support.
-- Tables created by the migration role must explicitly opt into client access.
alter default privileges in schema public revoke all on tables from public, anon, authenticated;
