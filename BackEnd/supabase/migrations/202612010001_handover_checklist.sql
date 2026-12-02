begin;

-- Tasks that must be done before a handover is complete.
create table public.handover_checklist_items (
    id uuid primary key default gen_random_uuid(),
    handover_id uuid not null references public.handovers (id) on delete cascade,
    title text not null check (char_length(btrim(title)) between 1 and 200),
    is_done boolean not null default false,
    completed_by uuid,
    completed_at timestamptz,
    created_by uuid not null,
    created_at timestamptz not null default now(),
    check (
        (is_done and completed_by is not null and completed_at is not null) or
        (not is_done and completed_by is null and completed_at is null)
    )
);

create index handover_checklist_items_handover
    on public.handover_checklist_items (handover_id, created_at, id);

-- Only the backend (service role) reads and writes this table.
alter table public.handover_checklist_items enable row level security;
revoke all on public.handover_checklist_items from public, anon, authenticated;
grant select, insert, update, delete on public.handover_checklist_items to service_role;

commit;