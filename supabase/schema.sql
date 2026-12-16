-- SCM-news: public comments (moderated) + personal kanban (owner only).
-- Apply with the Supabase SQL editor or psql. RLS is the security boundary:
--   comments: anon may read published rows and insert pending rows only;
--             only the authenticated owner updates/deletes (moderation).
--   kanban_cards: authenticated owner only (no anon access at all).

create extension if not exists "pgcrypto";

create table if not exists comments (
  id uuid primary key default gen_random_uuid(),
  page text not null check (page ~ '^/' and char_length(page) <= 300),
  author text not null check (char_length(author) between 1 and 80),
  body text not null check (char_length(body) between 1 and 2000),
  website text not null default '', -- honeypot: must stay empty
  status text not null default 'pending'
    check (status in ('pending', 'published', 'rejected')),
  reply text, -- owner's quick-reply (auto-answer templates), shown under the comment
  created_at timestamptz not null default now()
);
-- migration already applied to the live database:
--   alter table comments add column if not exists reply text;

create index if not exists comments_page_status_created
  on comments (page, status, created_at desc);

create table if not exists kanban_cards (
  id uuid primary key default gen_random_uuid(),
  title text not null check (char_length(title) between 1 and 200),
  note text not null default '' check (char_length(note) <= 1000),
  col text not null default 'backlog'
    check (col in ('backlog', 'doing', 'done')),
  position integer not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table comments enable row level security;
alter table kanban_cards enable row level security;

-- public: read only what is published
create policy comments_public_read_published
  on comments for select
  using (status = 'published');

-- public: may only add a comment that starts as pending, honeypot empty
create policy comments_public_insert_pending
  on comments for insert
  with check (status = 'pending' and website = '');

-- owner (authenticated): full moderation rights
create policy comments_owner_select
  on comments for select to authenticated using (true);
create policy comments_owner_update
  on comments for update to authenticated using (true) with check (true);
create policy comments_owner_delete
  on comments for delete to authenticated using (true);

-- owner only: the personal kanban has no anonymous access at all
create policy kanban_owner_all
  on kanban_cards for all to authenticated using (true) with check (true);

-- ==== migration applied2026-12-16 (cabinet MAX) ====
-- Applied live via SQL editor; kept here as source of truth:
--   alter table kanban_cards add column if not exists priority text not null default 'medium';
--   alter table kanban_cards add column if not exists due date;
--   create table subscribers (...); create table leads (...);
--   RLS: owner full access; anon may INSERT subscribers (public signup form later).

-- kanban priority + due date (cabinet MAX)
alter table kanban_cards add column if not exists priority text not null default 'medium';
alter table kanban_cards add column if not exists due date;

-- email subscribers (owner CRUD in cabinet; anon insert for public forms)
create table if not exists subscribers (
  id uuid primary key default gen_random_uuid(),
  email text not null unique check (email ~ '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$'),
  source text not null default 'cabinet',
  created_at timestamptz not null default now()
);

-- collaboration / HR leads with a simple pipeline status
create table if not exists leads (
  id uuid primary key default gen_random_uuid(),
  name text not null check (char_length(name) between 1 and 120),
  contact text not null default '',
  kind text not null default 'general',
  note text not null default '' check (char_length(note) <= 2000),
  status text not null default 'new' check (status in ('new', 'in_progress', 'done')),
  created_at timestamptz not null default now()
);

alter table subscribers enable row level security;
alter table leads enable row level security;

create policy subscribers_owner_all
  on subscribers for all to authenticated using (true) with check (true);
create policy subscribers_public_insert
  on subscribers for insert with check (email is not null);
create policy leads_owner_all
  on leads for all to authenticated using (true) with check (true);
