begin;
set local lock_timeout = '5s';
alter table public.contacts
    add column source_document_id uuid references public.documents(id) on delete set null,
    add column extraction_key text;
alter table public.contacts
    add constraint contacts_extraction_identity unique (handover_id, extraction_key);
commit;
