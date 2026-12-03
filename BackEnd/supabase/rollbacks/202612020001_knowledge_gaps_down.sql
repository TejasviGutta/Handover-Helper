begin;

-- Rollback for migrations/202612020001_knowledge_gaps.sql.
-- Kept outside supabase/migrations so the CLI never applies it as a migration.
-- Dropping the table also drops its index, constraints and grants.
-- WARNING: deletes every stored knowledge gap and answer.
drop table if exists public.knowledge_gaps;

commit;
