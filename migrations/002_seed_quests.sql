-- 002_seed_quests.sql
-- A small starter set so /quests/daily has something to return while you
-- build out the full 1,000+ library. Run after 001_daily_quests.sql.

insert into daily_quests (prompt, category) values
    ('Go somewhere in your city you''ve never been before.', 'discovery'),
    ('Find a building with a detail you''ve walked past without noticing.', 'architecture'),
    ('Find a place that teaches you something about where you live.', 'culture'),
    ('Find the nearest green space and spend five minutes there without your phone.', 'nature'),
    ('Order something you''ve never tried before.', 'food'),
    ('Find a piece of public art and figure out who made it.', 'art'),
    ('Stand somewhere higher than you usually go — a hill, a rooftop, a bridge.', 'discovery'),
    ('Notice three sounds you don''t usually pay attention to.', 'sensory'),
    ('Find a street named after something or someone, and find out why.', 'history'),
    ('Write down one thing about today you want to remember.', 'reflection')
on conflict do nothing;
