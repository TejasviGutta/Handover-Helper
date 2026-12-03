begin;

-- Apply after the Learn memory and knowledge_gaps migrations.
-- The existing conversation lock serializes this operation with ordinary saves.
create function public.save_learn_exchange_with_gap(
    p_conversation uuid, p_owner uuid, p_document uuid, p_request uuid,
    p_question text, p_answer text, p_gap_handover uuid,
    p_gap_question text, p_normalized_question text
)
returns setof public.learn_messages language plpgsql security definer set search_path = '' as $$
declare
    already_saved boolean;
    actor_role text;
    actor_email text;
    allowed boolean;
begin
    perform 1 from public.learn_conversations where id = p_conversation
        and owner_id = p_owner and document_id = p_document for update;
    if not found then raise exception 'Conversation not found' using errcode = '42501'; end if;

    select exists (
        select 1 from public.learn_messages where conversation_id = p_conversation
            and request_id = p_request
    ) into already_saved;

    -- The original RPC rechecks document access and locks the document and profile.
    -- Returned rows are buffered until this function succeeds.
    return query select * from public.save_learn_exchange(
        p_conversation, p_owner, p_document, p_request, p_question, p_answer,
        jsonb_build_array(jsonb_build_object('gap_recorded', true, 'handover_id', p_gap_handover))
    );
    if already_saved then return; end if;

    select role::text into actor_role from public.profiles where id = p_owner for share;
    if actor_role is null or actor_role = 'viewer' or not exists (
        select 1 from public.documents where id = p_document and handover_id = p_gap_handover
    ) then
        raise exception 'Gap access denied' using errcode = '42501';
    end if;

    select email into actor_email from auth.users
        where id = p_owner and email_confirmed_at is not null for share;
    select actor_role = 'admin' or coalesce(lower(btrim(actor_email)) in (
        lower(btrim(departing_employee)), lower(btrim(incoming_employee))
    ), false) into allowed from public.handovers where id = p_gap_handover for share;
    if not found then raise exception 'Gap access denied' using errcode = '42501'; end if;
    if not allowed then
        perform 1 from public.handover_members where handover_id = p_gap_handover
            and user_id = p_owner and role = 'contributor' for share;
        if not found then raise exception 'Gap access denied' using errcode = '42501'; end if;
    end if;

    insert into public.knowledge_gaps as gap (handover_id, question, normalized_question, created_by)
        values (p_gap_handover, p_gap_question, p_normalized_question, p_owner)
    on conflict (handover_id, normalized_question) do update
        set times_asked = gap.times_asked + 1, last_asked_at = now();
end $$;

revoke all on function public.save_learn_exchange_with_gap(uuid, uuid, uuid, uuid, text, text, uuid, text, text)
    from public, anon, authenticated;
grant execute on function public.save_learn_exchange_with_gap(uuid, uuid, uuid, uuid, text, text, uuid, text, text)
    to service_role;
commit;
