-- Run this once in your Supabase Dashboard -> SQL Editor.
-- It enables per-user isolation for uploaded PDFs and per-user chat history.

-- 1. Add user_id to document_chunks and enable Row Level Security (RLS)
alter table public.document_chunks
  add column if not exists user_id uuid references auth.users(id) on delete cascade;

create index if not exists document_chunks_user_id_idx
  on public.document_chunks (user_id);

alter table public.document_chunks enable row level security;

drop policy if exists "Users can view own chunks" on public.document_chunks;
create policy "Users can view own chunks"
  on public.document_chunks for select
  using (auth.uid() = user_id);

drop policy if exists "Users can insert own chunks" on public.document_chunks;
create policy "Users can insert own chunks"
  on public.document_chunks for insert
  with check (auth.uid() = user_id);

drop policy if exists "Users can delete own chunks" on public.document_chunks;
create policy "Users can delete own chunks"
  on public.document_chunks for delete
  using (auth.uid() = user_id);

-- Note: If you created a permissive test policy earlier (e.g. "Allow all"),
-- remove it in Supabase -> Authentication -> Policies -> document_chunks
-- so users cannot read or delete other users' chunks.

-- 2. Scope vector similarity search to the authenticated user (auth.uid())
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
  similarity float
)
language sql
stable
as $$
  select
    dc.document_name,
    dc.page_number,
    dc.content,
    1 - (dc.embedding <=> query_embedding) as similarity
  from public.document_chunks dc
  where dc.user_id = auth.uid()
  order by dc.embedding <=> query_embedding
  limit match_count;
$$;

-- 3. Per-user chat sessions and messages
create table if not exists public.chats (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade default auth.uid(),
  title text not null default 'New chat',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists chats_user_id_updated_idx
  on public.chats (user_id, updated_at desc);

alter table public.chats enable row level security;

drop policy if exists "Users manage own chats" on public.chats;
create policy "Users manage own chats"
  on public.chats for all
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

create table if not exists public.chat_messages (
  id uuid primary key default gen_random_uuid(),
  chat_id uuid not null references public.chats(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade default auth.uid(),
  role text not null check (role in ('user', 'assistant')),
  content text not null,
  sources jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists chat_messages_chat_id_created_idx
  on public.chat_messages (chat_id, created_at asc);

alter table public.chat_messages enable row level security;

drop policy if exists "Users manage own chat messages" on public.chat_messages;
create policy "Users manage own chat messages"
  on public.chat_messages for all
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

-- 4. Grant table, sequence, and RPC privileges to authenticated users
grant usage on schema public to authenticated;
grant select, insert, delete on public.document_chunks to authenticated;
grant select, insert, update, delete on public.chats to authenticated;
grant select, insert, update, delete on public.chat_messages to authenticated;
grant usage, select on all sequences in schema public to authenticated;
grant execute on function public.match_document_chunks(vector(384), int) to authenticated;
