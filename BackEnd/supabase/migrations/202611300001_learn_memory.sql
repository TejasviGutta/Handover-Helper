begin;

create table public.learn_conversations (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null references auth.users(id) on delete cascade,
    document_id uuid not null references public.documents(id) on delete cascade,
    title text not null default 'New conversation' check (char_length(title) between 1 and 200),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create index learn_conversations_owner_document on public.learn_conversations(owner_id, document_id, updated_at desc, id);

create table public.learn_messages (
    id bigint generated always as identity primary key,
    conversation_id uuid not null references public.learn_conversations(id) on delete cascade,
    request_id uuid not null,
    role text not null check (role in ('user', 'assistant')),
    content text not null check (char_length(content) between 1 and 20000),
    sources jsonb not null default '[]'::jsonb check (jsonb_typeof(sources) = 'array'),
    created_at timestamptz not null default now(),
    unique (conversation_id, request_id, role)
);
create index learn_messages_order on public.learn_messages(conversation_id, id);

alter table public.learn_conversations enable row level security;
alter table public.learn_messages enable row level security;
-- All client access goes through the authenticated API; service_role bypasses RLS.
revoke all on public.learn_conversations, public.learn_messages from public, anon, authenticated;
grant select, insert, update on public.learn_conversations to service_role;
grant select on public.learn_messages to service_role;

-- A retry with the same request ID returns the original completed pair. Both rows
-- and the timestamp update commit together; no raw text is passed to this function.
create function public.save_learn_exchange(p_conversation uuid, p_owner uuid, p_document uuid,
    p_request uuid, p_question text, p_answer text, p_sources jsonb)
returns setof public.learn_messages language plpgsql security definer set search_path = '' as $$
declare
    doc public.documents%rowtype;
    actor_role text;
    actor_email text;
begin
    perform 1 from public.learn_conversations where id = p_conversation
        and owner_id = p_owner and document_id = p_document for update;
    if not found then raise exception 'Conversation not found' using errcode = '42501'; end if;
    -- Lock the rows that grant access until the exchange commits.
    select * into doc from public.documents where id = p_document for share;
    if not found or doc.status is distinct from 'redacted' then
        raise exception 'Document unavailable' using errcode = '42501';
    end if;
    select role::text into actor_role from public.profiles where id = p_owner for share;
    if not found then raise exception 'Document unavailable' using errcode = '42501'; end if;
    if doc.uploaded_by is distinct from p_owner and coalesce(actor_role, '') <> 'admin' then
        select email into actor_email from auth.users
            where id = p_owner and email_confirmed_at is not null for share;
        perform 1 from public.handovers where id = doc.handover_id
            and lower(btrim(actor_email)) in (lower(btrim(departing_employee)), lower(btrim(incoming_employee)))
            for share;
        if not found then raise exception 'Document unavailable' using errcode = '42501'; end if;
    end if;
    if not exists (select 1 from public.learn_messages where conversation_id = p_conversation and request_id = p_request) then
        insert into public.learn_messages(conversation_id, request_id, role, content, sources)
        values (p_conversation, p_request, 'user', p_question, '[]'::jsonb),
               (p_conversation, p_request, 'assistant', p_answer, p_sources);
        update public.learn_conversations set updated_at = now() where id = p_conversation;
    end if;
    return query select * from public.learn_messages where conversation_id = p_conversation
        and request_id = p_request order by id;
end $$;
revoke all on function public.save_learn_exchange(uuid, uuid, uuid, uuid, text, text, jsonb) from public, anon, authenticated;
grant execute on function public.save_learn_exchange(uuid, uuid, uuid, uuid, text, text, jsonb) to service_role;
commit;
