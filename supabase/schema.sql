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
