-- Схема для сервера в России (PostgreSQL 16/17 + PostgREST). Только структура, данных нет.
-- Повторяет таблицы и политики Supabase (проект wutccqywflfwqmjnjssi, снято 2026-12-30 через read-only запросы).
-- НЕ ПРИМЕНЯТЬ без проверки владельцем. Перед применением заменить OWNER_UID_PLACEHOLDER на UUID владельца.

-- 1. Роли для PostgREST
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN CREATE ROLE anon NOLOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
END $$;

-- 2. Замена auth.uid() из Supabase: берём поле sub из JWT, который проверяет PostgREST
CREATE OR REPLACE FUNCTION public.auth_uid() RETURNS uuid
LANGUAGE sql STABLE AS $$
  SELECT NULLIF(current_setting('request.jwt.claims', true)::json->>'sub', '')::uuid
$$;

-- 3. Таблицы (колонки как в Supabase)
CREATE TABLE IF NOT EXISTS public.comments (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  page text NOT NULL,
  author text NOT NULL,
  body text NOT NULL,
  website text NOT NULL,
  status text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  reply text,
  rating smallint,
  position text,
  company text,
  company_public boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS public.kanban_cards (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  title text NOT NULL,
  note text NOT NULL,
  col text NOT NULL,
  position integer NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  priority text NOT NULL,
  due date
);

CREATE TABLE IF NOT EXISTS public.leads (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL,
  contact text NOT NULL,
  kind text NOT NULL,
  note text NOT NULL,
  status text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.subscribers (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email text NOT NULL,
  source text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- 4. RLS обязательно включить до выдачи прав anon
ALTER TABLE public.comments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.kanban_cards ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.leads ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.subscribers ENABLE ROW LEVEL SECURITY;

-- 5. Политики (повторяют Supabase; владелец = OWNER_UID_PLACEHOLDER)
-- Комментарии: читать опубликованные может любой; писать — только pending с пустым honeypot
CREATE POLICY comments_public_read_published ON public.comments FOR SELECT TO anon, authenticated
  USING (status = 'published');
CREATE POLICY comments_public_insert_pending ON public.comments FOR INSERT TO anon, authenticated
  WITH CHECK (status = 'pending' AND website = '');
CREATE POLICY comments_owner_select ON public.comments FOR SELECT TO authenticated
  USING (public.auth_uid() = 'OWNER_UID_PLACEHOLDER'::uuid);
CREATE POLICY comments_owner_update ON public.comments FOR UPDATE TO authenticated
  USING (public.auth_uid() = 'OWNER_UID_PLACEHOLDER'::uuid)
  WITH CHECK (public.auth_uid() = 'OWNER_UID_PLACEHOLDER'::uuid);
CREATE POLICY comments_owner_delete ON public.comments FOR DELETE TO authenticated
  USING (public.auth_uid() = 'OWNER_UID_PLACEHOLDER'::uuid);

-- Кабинет владельца: только владелец
CREATE POLICY kanban_owner_all ON public.kanban_cards FOR ALL TO authenticated
  USING (public.auth_uid() = 'OWNER_UID_PLACEHOLDER'::uuid)
  WITH CHECK (public.auth_uid() = 'OWNER_UID_PLACEHOLDER'::uuid);
CREATE POLICY leads_owner_all ON public.leads FOR ALL TO authenticated
  USING (public.auth_uid() = 'OWNER_UID_PLACEHOLDER'::uuid)
  WITH CHECK (public.auth_uid() = 'OWNER_UID_PLACEHOLDER'::uuid);

-- Подписки: анонимно можно добавить email; читать и удалять — только владелец
CREATE POLICY subscribers_public_insert ON public.subscribers FOR INSERT TO anon, authenticated
  WITH CHECK (email IS NOT NULL);
CREATE POLICY subscribers_owner_all ON public.subscribers FOR ALL TO authenticated
  USING (public.auth_uid() = 'OWNER_UID_PLACEHOLDER'::uuid)
  WITH CHECK (public.auth_uid() = 'OWNER_UID_PLACEHOLDER'::uuid);

-- 6. Права на таблицы
GRANT USAGE ON SCHEMA public TO anon, authenticated;
GRANT SELECT, INSERT ON public.comments TO anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.comments TO authenticated;
GRANT INSERT ON public.subscribers TO anon;
GRANT ALL ON public.leads, public.kanban_cards, public.subscribers TO authenticated;

-- ВНИМАНИЕ (расхождение, проверить до переноса):
-- В Supabase на таблице leads есть только политика владельца. Значит, анонимная отправка
-- формы заявки в leads, судя по политикам, не проходит RLS. Нужно проверить js/lead-form.js
-- и поведение формы на сайте, прежде чем добавлять анонимную вставку в leads.
