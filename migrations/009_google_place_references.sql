-- Google catalogue entries retain IDs and app-defined discovery groups only.
-- Provider content is fetched on demand; never store fake coordinates.
alter table curated_places alter column latitude drop not null;
alter table curated_places alter column longitude drop not null;
alter table curated_places alter column location drop not null;
