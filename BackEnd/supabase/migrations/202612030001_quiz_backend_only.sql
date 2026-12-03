begin;

-- FastAPI uses the service role after checking the caller's quiz and handover access.
revoke all privileges on table
  public.quizzes, public.quiz_questions, public.quiz_documents, public.quiz_attempts
  from public, anon, authenticated;

do $quiz_privileges$
declare
  quiz_table regclass;
  column_list text;
  client_role name;
begin
  foreach quiz_table in array array[
    'public.quizzes'::regclass,
    'public.quiz_questions'::regclass,
    'public.quiz_documents'::regclass,
    'public.quiz_attempts'::regclass
  ]
  loop
    select string_agg(format('%I', attname), ', ' order by attnum)
      into column_list
      from pg_catalog.pg_attribute
     where attrelid = quiz_table and attnum > 0 and not attisdropped;

    execute format(
      'revoke all privileges (%s) on table %s from public, anon, authenticated',
      column_list, quiz_table
    );
    execute format('alter table %s enable row level security', quiz_table);

    -- Abort if a client can still access a table through another role.
    foreach client_role in array array['anon'::name, 'authenticated'::name]
    loop
      if has_table_privilege(client_role, quiz_table, 'DELETE, TRUNCATE, TRIGGER')
         or has_any_column_privilege(client_role, quiz_table, 'SELECT, INSERT, UPDATE, REFERENCES')
      then
        raise exception 'Quiz privileges remain for % on %', client_role, quiz_table;
      end if;
    end loop;
  end loop;
end;
$quiz_privileges$;

grant select, insert, update on table public.quizzes to service_role;
grant select, insert, delete on table public.quiz_questions, public.quiz_documents to service_role;
grant select, insert on table public.quiz_attempts to service_role;

-- save_quiz is SECURITY INVOKER and uses the service-role grants above.
revoke execute on function public.save_quiz(uuid, uuid, uuid, text, text, text, uuid[], jsonb)
  from public, anon, authenticated;
grant execute on function public.save_quiz(uuid, uuid, uuid, text, text, text, uuid[], jsonb)
  to service_role;

commit;
