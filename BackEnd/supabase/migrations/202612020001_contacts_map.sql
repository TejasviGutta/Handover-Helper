begin;
set local lock_timeout = '5s';

create table public.contacts (
    id uuid primary key default gen_random_uuid(),
    handover_id uuid not null references public.handovers(id) on delete cascade,
    name text not null check (char_length(btrim(name)) between 1 and 200),
    email text not null check (char_length(email) <= 254 and email ~ '^[^[:space:]@<>]+@[^[:space:]@<>]+\.[^[:space:]@<>]+$'),
    role text not null check (char_length(btrim(role)) between 1 and 200),
    responsibility text not null default '' check (char_length(responsibility) <= 2000),
    revision integer not null default 1 check (revision >= 1),
    created_by uuid not null,
    created_at timestamptz not null default now()
);
create index contacts_handover_name on public.contacts(handover_id, name, id);
alter table public.contacts enable row level security;
revoke all on public.contacts from public, anon, authenticated;
grant select, insert, update, delete on public.contacts to service_role;
commit;
