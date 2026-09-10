-- Supabase Storage prerequisite for frontend quest completion.
begin;
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('quest-photos', 'quest-photos', false, 10485760, array['image/jpeg'])
on conflict (id) do update set public = false,
    file_size_limit = excluded.file_size_limit, allowed_mime_types = excluded.allowed_mime_types;
create policy "Users can upload their quest photos" on storage.objects
    for insert to authenticated
    with check (bucket_id = 'quest-photos' and (storage.foldername(name))[1] = auth.uid()::text);
create policy "Users can read their quest photos" on storage.objects
    for select to authenticated
    using (bucket_id = 'quest-photos' and (storage.foldername(name))[1] = auth.uid()::text);
create policy "Users can delete their quest photos" on storage.objects
    for delete to authenticated
    using (bucket_id = 'quest-photos' and (storage.foldername(name))[1] = auth.uid()::text);
commit;
