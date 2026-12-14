create table public.studio_settings (id text primary key, value jsonb not null);
create table public.studio_jobs (
 id text primary key, name text not null, title text not null,
 md5 text unique, sha256 text unique,
 state text not null default 'queued', error text not null default '',
 duration numeric, has_audio boolean, youtube_id text,
 reserved_day date, reserved_at timestamptz, run_id text,
 created_at timestamptz not null default now(), uploaded_at timestamptz
);
create index studio_jobs_queue on public.studio_jobs (state,created_at);
alter table public.studio_settings enable row level security;
alter table public.studio_jobs enable row level security;
revoke all on public.studio_settings,public.studio_jobs from anon,authenticated;
grant all on public.studio_settings,public.studio_jobs to service_role;
create function public.studio_claim(p_run_id text) returns setof public.studio_jobs
language plpgsql security invoker set search_path='' as $$
declare chosen text; today date := (now() at time zone 'Asia/Kolkata')::date;
begin
 perform pg_advisory_xact_lock(7823491);
 if not coalesce((select (value->>'enabled')::boolean from public.studio_settings where id='config'),false) then return; end if;
 if (select count(*) from public.studio_jobs where reserved_day=today)>=5 then return; end if;
 if exists(select 1 from public.studio_jobs where run_id=p_run_id) then return; end if;
 if exists(select 1 from public.studio_jobs where state in ('processing','uploading','uncertain')) then return; end if;
 select id into chosen from public.studio_jobs where state='queued' order by created_at,id limit 1 for update skip locked;
 if chosen is null then return; end if;
 return query update public.studio_jobs set state='processing',reserved_at=now(),reserved_day=today,run_id=p_run_id where id=chosen returning *;
end $$;
revoke all on function public.studio_claim(text) from public,anon,authenticated;
grant execute on function public.studio_claim(text) to service_role;
