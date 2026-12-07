-- Run this once in AskBase's Supabase Dashboard -> SQL Editor.
-- Adds encrypted Spacie connection storage and sync metadata on document_chunks.

-- 1. Store each user's encrypted Spacie Personal Access Token
create table if not exists public.spacie_connections (
  user_id uuid primary key references auth.users(id) on delete cascade,
  spacie_base_url text not null,
  token_encrypted text not null,
  spacie_email text,
  last_synced_at timestamptz,
  created_at timestamptz not null default now()
);

alter table public.spacie_connections enable row level security;

drop policy if exists "Users manage own spacie connection" on public.spacie_connections;
create policy "Users manage own spacie connection"
  on public.spacie_connections for all
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

-- 2. Track synced Spacie items on AskBase's existing document_chunks table
alter table public.document_chunks
  add column if not exists source text not null default 'upload',
  add column if not exists external_id text,
  add column if not exists source_tab_name text;

create index if not exists document_chunks_user_source_external_idx
  on public.document_chunks (user_id, source, external_id)
  where external_id is not null;

-- 3. Include source and source_tab_name in vector similarity search results
drop function if exists public.match_document_chunks(vector, int);
drop function if exists public.match_document_chunks(vector(384), int);

create or replace function public.match_document_chunks(
  query_embedding vector(384),
  match_count int default 5
)
returns table (
  document_name text,
  page_number int,
  content text,
  source text,
  source_tab_name text,
  similarity float
)
language sql
stable
as $$
  select
    dc.document_name,
    dc.page_number,
    dc.content,
    dc.source,
    dc.source_tab_name,
    1 - (dc.embedding <=> query_embedding) as similarity
  from public.document_chunks dc
  where dc.user_id = auth.uid()
  order by dc.embedding <=> query_embedding
  limit match_count;
$$;

-- 4. Grant privileges to authenticated users
grant select, insert, update, delete on public.spacie_connections to authenticated;
grant execute on function public.match_document_chunks(vector(384), int) to authenticated;
