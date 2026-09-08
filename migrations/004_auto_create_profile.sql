-- 004_auto_create_profile.sql
-- Run after 001, 002, 003.
--
-- Fires once per new auth.users row (i.e. at signup, regardless of whether
-- email confirmation is pending). Creates a bare user_preferences row so
-- profile data always has somewhere to land — the onboarding endpoint's
-- existing upsert (insert ... on conflict do update) then fills it in.
-- This means an unconfirmed or onboarding-abandoning user still has a row,
-- rather than the app depending on /users/onboarding being called
-- successfully to ever create one.

create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.user_preferences (user_id)
  values (new.id)
  on conflict (user_id) do nothing;

  return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;

create trigger on_auth_user_created
  after insert on auth.users
  for each row
  execute function public.handle_new_user();
