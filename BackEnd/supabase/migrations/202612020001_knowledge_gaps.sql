begin;

-- Questions the handover guide could not answer ("Close the gaps" step).
-- Apply after 202611180003_handover_members.sql.
create table public.knowledge_gaps (
    id uuid primary key default gen_random_uuid(),
    handover_id uuid not null references public.handovers (id) on delete cascade,
    question text not null check (char_length(btrim(question)) between 1 and 1000),
    -- Lowercase, trimmed, single spaces. Computed by the backend; used to merge duplicates.
    normalized_question text not null
        check (char_length(normalized_question) between 1 and 1000
            and normalized_question = btrim(normalized_question)),
    times_asked integer not null default 1 check (times_asked >= 1),
    status text not null default 'open'
        check (status in ('open', 'answered', 'dismissed')),
    answer text check (char_length(answer) <= 5000),
    answered_by uuid references auth.users (id) on delete set null,
    answered_at timestamptz,
    created_by uuid references auth.users (id) on delete set null,
    created_at timestamptz not null default now(),
    last_asked_at timestamptz not null default now(),
    constraint knowledge_gaps_handover_question_key unique (handover_id, normalized_question),
    constraint knowledge_gaps_answered_has_answer check (
        status <> 'answered' or (answer is not null and btrim(answer) <> '')
    )
);

-- Gap list: one handover, filtered by status, most asked first.
create index knowledge_gaps_handover_status
    on public.knowledge_gaps (handover_id, status, times_asked desc, last_asked_at desc);

alter table public.knowledge_gaps enable row level security;
-- No policies: all client access goes through the authenticated API, which checks
-- handover access (admin, departing, incoming, members); service_role bypasses RLS.
revoke all on public.knowledge_gaps from public, anon, authenticated;
grant select, insert, update on public.knowledge_gaps to service_role;

commit;
