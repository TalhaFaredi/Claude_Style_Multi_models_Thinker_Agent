-- 13. Data model for Thinker v4 (HIVE)
-- Target: Supabase Postgres 17 with extensions pgvector (>= 0.8), pg_trgm, pgcrypto.
-- Apply through Alembic migrations (backend/migrations). This file is the reference schema.
-- Conventions: ids are text with a type prefix (ULID), e.g. 'run_01J...'; timestamps are timestamptz in UTC.
-- Row-level security (RLS) is enabled on every user-data table. The backend connects as role "app_backend"
-- (not a superuser), and sets "SET LOCAL app.user_id = '<uuid>'" in each transaction. Policies use app_uid().

create extension if not exists vector;
create extension if not exists pg_trgm;
create extension if not exists pgcrypto;

create or replace function app_uid() returns uuid
language sql stable as $$
  select coalesce(
    auth.uid(),
    nullif(current_setting('app.user_id', true), '')::uuid
  )
$$;

-- ---------------------------------------------------------------------------------------------
-- Accounts and organization
-- ---------------------------------------------------------------------------------------------
create table profiles (
  id                 uuid primary key references auth.users(id) on delete cascade,
  display_name       text not null default '',
  plan               text not null default 'free' check (plan in ('free','pro','team','enterprise','admin')),
  settings           jsonb not null default '{}'::jsonb,   -- theme, language, default_mode, auto_approve_usd, private_mode
  monthly_budget_usd numeric(12,4) not null default 5.0,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now()
);

create table projects (
  id           text primary key,
  owner_id     uuid not null references profiles(id) on delete cascade,
  name         text not null check (char_length(name) between 1 and 120),
  instructions text not null default '' check (char_length(instructions) <= 20000),
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);
create index projects_owner_idx on projects(owner_id);

create table api_keys (                       -- bring your own key (encrypted with envelope encryption)
  id         text primary key,
  owner_id   uuid not null references profiles(id) on delete cascade,
  provider   text not null check (provider in ('openrouter','e2b','daytona','exa','brave','tavily')),
  enc_key    bytea not null,
  key_last4  text not null,
  created_at timestamptz not null default now(),
  unique (owner_id, provider)
);

-- ---------------------------------------------------------------------------------------------
-- Chats, messages, runs
-- ---------------------------------------------------------------------------------------------
create table chats (
  id             text primary key,
  owner_id       uuid not null references profiles(id) on delete cascade,
  project_id     text references projects(id) on delete set null,
  title          text not null default 'New chat',
  mode_default   text not null default 'auto' check (mode_default in ('auto','fast','think','deep','agent')),
  temporary      boolean not null default false,
  memory_enabled boolean not null default true,
  pinned_model   text,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  archived_at    timestamptz
);
create index chats_owner_updated_idx on chats(owner_id, updated_at desc);

create table messages (
  id         text primary key,
  chat_id    text not null references chats(id) on delete cascade,
  owner_id   uuid not null references profiles(id) on delete cascade,
  seq        integer not null,                                  -- order inside the chat, append-only
  role       text not null check (role in ('user','assistant','system','tool')),
  content    jsonb not null,                                    -- list of blocks: text, file_ref, artifact_ref, citation, tool_summary
  text       text not null default '',                          -- plain text for search
  run_id     text,
  created_at timestamptz not null default now(),
  tsv        tsvector generated always as (to_tsvector('simple', coalesce(text, ''))) stored,
  unique (chat_id, seq)
);
create index messages_tsv_idx on messages using gin(tsv);
create index messages_owner_created_idx on messages(owner_id, created_at desc);

create table runs (
  id             text primary key,
  chat_id        text not null references chats(id) on delete cascade,
  owner_id       uuid not null references profiles(id) on delete cascade,
  user_message_id text not null references messages(id) on delete cascade,
  mode           text not null check (mode in ('auto','fast','think','deep','agent')),
  tier           text check (tier in ('T0','T1','T2','T3','T4','T5')),
  status         text not null default 'queued'
                 check (status in ('queued','running','waiting_approval','waiting_user','completed','failed','cancelled')),
  triage         jsonb,
  tier_decision  jsonb,
  budget_usd     numeric(12,6) not null,
  cost_usd       numeric(12,6) not null default 0,
  cost_estimated boolean not null default false,
  stop_reason    text,
  error          jsonb,
  worker_id      text,
  heartbeat_at   timestamptz,
  created_at     timestamptz not null default now(),
  started_at     timestamptz,
  finished_at    timestamptz
);
create index runs_chat_idx on runs(chat_id, created_at desc);
create index runs_status_idx on runs(status) where status in ('queued','running');

create table run_steps (                      -- durable checkpoints, one row per idempotent step
  run_id      text not null references runs(id) on delete cascade,
  step_key    text not null,                 -- deterministic key, e.g. 'propose:glm-5.3:pot:1'
  kind        text not null,                 -- triage | propose | verify | readout | crossexam | plan | task | assemble | finalize
  status      text not null check (status in ('pending','running','done','failed','skipped')),
  attempt     integer not null default 0,
  input       jsonb,
  output      jsonb,
  started_at  timestamptz,
  finished_at timestamptz,
  primary key (run_id, step_key)
);

create table run_plans (
  run_id      text not null references runs(id) on delete cascade,
  version     integer not null,
  graph       jsonb not null,                -- TaskGraph (03 section 4.10)
  change_note text,
  approved_at timestamptz,
  created_at  timestamptz not null default now(),
  primary key (run_id, version)
);

create table run_events (                     -- archive of the Redis UI stream ev:{run_id}
  run_id     text not null references runs(id) on delete cascade,
  seq        bigint not null,
  event_id   text not null,                  -- Redis stream id, used as SSE id
  type       text not null,
  payload    jsonb not null,
  created_at timestamptz not null default now(),
  primary key (run_id, seq)
);

create table candidates (
  id          text primary key,
  run_id      text not null references runs(id) on delete cascade,
  model       text not null,
  strategy    text not null,
  effort      text not null,
  answer_type text not null,
  final       text,
  summary     text not null default '',
  text_ref    text,                          -- storage path when the full text is large
  usage       jsonb not null,
  confidence  real,
  created_at  timestamptz not null default now()
);
create index candidates_run_idx on candidates(run_id);

create table verifications (
  id           text primary key,
  run_id       text not null references runs(id) on delete cascade,
  candidate_id text not null references candidates(id) on delete cascade,
  verifier     text not null,
  vgroup       text not null,
  verdict      text not null check (verdict in ('pass','fail','abstain')),
  score        real,
  notes        text not null default '',
  evidence_ref text,
  cost_usd     numeric(12,6) not null default 0,
  created_at   timestamptz not null default now()
);
create index verifications_run_idx on verifications(run_id);

create table engine_decisions (               -- learning data for the VOC gain model (03 section 7)
  id              bigserial primary key,
  run_id          text not null references runs(id) on delete cascade,
  seq             integer not null,
  state_features  jsonb not null,
  action          jsonb not null,
  predicted_gain  real,
  predicted_cost  numeric(12,6),
  actual_cost     numeric(12,6),
  outcome         jsonb,
  created_at      timestamptz not null default now()
);
create index engine_decisions_run_idx on engine_decisions(run_id);

create table bus_insights (
  id         text primary key,               -- Redis stream id
  run_id     text not null references runs(id) on delete cascade,
  task_id    text,
  agent_id   text,
  source     text not null check (source in ('agent','verifier','tool','system')),
  kind       text not null check (kind in ('fact','evidence','constraint','subresult','test','deadend','question','candidate','stop')),
  text       text not null check (char_length(text) <= 280),
  refs       jsonb not null default '[]'::jsonb,
  confidence real,
  verified   boolean not null default false,
  phase      text not null check (phase in ('propose','deliberate','plan')),
  created_at timestamptz not null default now()
);
create index bus_insights_run_idx on bus_insights(run_id);

create table llm_calls (
  id                 text primary key,
  run_id             text references runs(id) on delete cascade,
  owner_id           uuid references profiles(id) on delete set null,
  role               text not null,
  model              text not null,          -- concrete model returned by the provider
  provider           text,
  strategy           text,
  effort             text,
  input_tokens       integer not null default 0,
  cached_tokens      integer not null default 0,
  cache_write_tokens integer not null default 0,
  output_tokens      integer not null default 0,
  reasoning_tokens   integer not null default 0,
  cost_usd           numeric(12,6) not null default 0,
  cost_source        text not null check (cost_source in ('reported','generation_api','estimated')),
  latency_ms         integer,
  ttft_ms            integer,
  finish_reason      text,
  ok                 boolean not null,
  error              text,
  generation_id      text,
  created_at         timestamptz not null default now()
);
create index llm_calls_run_idx on llm_calls(run_id);
create index llm_calls_owner_created_idx on llm_calls(owner_id, created_at desc);

create table tool_calls (
  id          text primary key,
  run_id      text not null references runs(id) on delete cascade,
  agent_id    text,
  tool        text not null,
  args        jsonb not null,                -- secrets redacted before insert
  result_ref  text,
  status      text not null check (status in ('ok','error','denied','timeout','cancelled')),
  permission  text not null check (permission in ('auto','asked_allowed','asked_denied','always_allowed')),
  latency_ms  integer,
  cost_usd    numeric(12,6) not null default 0,
  created_at  timestamptz not null default now()
);
create index tool_calls_run_idx on tool_calls(run_id);

-- ---------------------------------------------------------------------------------------------
-- Files and retrieval
-- ---------------------------------------------------------------------------------------------
create table files (
  id             text primary key,
  owner_id       uuid not null references profiles(id) on delete cascade,
  chat_id        text references chats(id) on delete cascade,
  project_id     text references projects(id) on delete cascade,
  name           text not null,
  mime           text not null,
  size_bytes     bigint not null check (size_bytes > 0),
  sha256         text not null,
  storage_path   text not null,
  status         text not null default 'uploaded'
                 check (status in ('uploaded','detected','fast_text','ocr','ready_fast','enriching','ready','failed')),
  pages          integer,
  tokens         integer,
  text_layer     boolean,
  weak_pages     integer[] not null default '{}',
  card           jsonb,
  parser_version text not null default 'p1',
  error          text,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now()
);
create index files_owner_sha_idx on files(owner_id, sha256);
create index files_chat_idx on files(chat_id);

create table file_pages (                     -- content addressed: reused when the same file is uploaded again
  file_sha256     text not null,
  parser_version  text not null,
  page_no         integer not null,
  text            text not null,
  tables          jsonb not null default '[]'::jsonb,
  ocr_confidence  real,
  char_offsets    jsonb,                     -- for citation highlighting
  primary key (file_sha256, parser_version, page_no)
);

create table chunks (
  id           text primary key,
  file_id      text not null references files(id) on delete cascade,
  owner_id     uuid not null references profiles(id) on delete cascade,
  page_start   integer not null,
  page_end     integer not null,
  section_path text not null default '',
  text         text not null,
  tokens       integer not null,
  embedding    halfvec(1536),
  tsv          tsvector generated always as (to_tsvector('simple', section_path || ' ' || text)) stored,
  created_at   timestamptz not null default now()
);
create index chunks_file_idx on chunks(file_id);
create index chunks_tsv_idx on chunks using gin(tsv);
create index chunks_embedding_idx on chunks using hnsw (embedding halfvec_cosine_ops) with (m = 16, ef_construction = 64);

-- ---------------------------------------------------------------------------------------------
-- Artifacts
-- ---------------------------------------------------------------------------------------------
create table artifacts (
  id              text primary key,
  owner_id        uuid not null references profiles(id) on delete cascade,
  chat_id         text not null references chats(id) on delete cascade,
  run_id          text references runs(id) on delete set null,
  title           text not null,
  type            text not null check (type in ('markdown','code','html','react','svg','mermaid','chart','pdf','docx','pptx','xlsx','image','mcp_app')),
  current_version integer not null default 1,
  visibility      text not null default 'private' check (visibility in ('private','link')),
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);
create index artifacts_chat_idx on artifacts(chat_id);

create table artifact_versions (
  artifact_id    text not null references artifacts(id) on delete cascade,
  version        integer not null,
  storage_path   text not null,
  preview_path   text,
  size_bytes     bigint not null,
  sha256         text not null,
  source         text not null check (source in ('create','patch','user_edit','regenerate','builder')),
  parent_version integer,
  checks         jsonb,
  created_at     timestamptz not null default now(),
  primary key (artifact_id, version)
);

create table shares (
  token      text primary key,               -- random 32 bytes, base64url
  owner_id   uuid not null references profiles(id) on delete cascade,
  kind       text not null check (kind in ('artifact','chat')),
  target_id  text not null,
  expires_at timestamptz,
  revoked_at timestamptz,
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------------------------
-- Memory
-- ---------------------------------------------------------------------------------------------
create table memory_facts (
  id                text primary key,
  owner_id          uuid not null references profiles(id) on delete cascade,
  project_id        text references projects(id) on delete cascade,
  text              text not null check (char_length(text) <= 1000),
  embedding         halfvec(1536),
  source_message_id text references messages(id) on delete set null,
  valid_from        timestamptz not null default now(),
  replaced_by       text references memory_facts(id),
  deleted_at        timestamptz,
  created_at        timestamptz not null default now()
);
create index memory_facts_owner_idx on memory_facts(owner_id) where deleted_at is null;

create table chat_ledgers (
  chat_id    text primary key references chats(id) on delete cascade,
  owner_id   uuid not null references profiles(id) on delete cascade,
  items      jsonb not null default '[]'::jsonb,
  updated_at timestamptz not null default now()
);

create table chat_summaries (
  id         text primary key,
  chat_id    text not null references chats(id) on delete cascade,
  owner_id   uuid not null references profiles(id) on delete cascade,
  from_seq   integer not null,
  to_seq     integer not null,
  text       text not null,
  checked    boolean not null default false,
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------------------------
-- Models, router statistics, verifier calibration (system tables, no user data)
-- ---------------------------------------------------------------------------------------------
create table models (
  id                   text primary key,
  name                 text not null,
  vendor               text not null,
  family               text not null,
  context_length       integer not null,
  max_output           integer,
  price_in             numeric(12,6),         -- $ per million tokens; null means unknown (not selectable)
  price_out            numeric(12,6),
  price_cache_read     numeric(12,6),
  price_cache_write    numeric(12,6),
  price_request        numeric(12,6) not null default 0,
  supported_parameters text[] not null default '{}',
  reasoning            jsonb not null default '{}'::jsonb,
  modalities           jsonb not null default '{}'::jsonb,
  open_weights         boolean not null default false,
  tier_quality         smallint check (tier_quality between 1 and 5),
  roles_allowed        text[] not null default '{}',
  quirks               jsonb not null default '{}'::jsonb,
  status               text not null default 'active' check (status in ('active','deprecated','unavailable')),
  why_unavailable      text,
  catalog_version      integer not null,
  updated_at           timestamptz not null default now()
);

create table model_prices (
  model_id          text not null references models(id) on delete cascade,
  valid_from        timestamptz not null,
  price_in          numeric(12,6),
  price_out         numeric(12,6),
  price_cache_read  numeric(12,6),
  price_cache_write numeric(12,6),
  primary key (model_id, valid_from)
);

create table query_clusters (
  id         integer not null,
  version    integer not null,
  centroid   halfvec(1536) not null,
  label      text not null,
  domain     text not null,
  size       integer not null,
  created_at timestamptz not null default now(),
  primary key (version, id)
);

create table arm_stats (
  arm_id          text not null,             -- "{model}|{strategy}|{effort}"
  cluster_version integer not null,
  cluster_id      integer not null,
  n               real not null default 0,   -- weighted tries
  s               real not null default 0,   -- weighted successes
  cost_mean       numeric(12,6),
  cost_p90        numeric(12,6),
  latency_p50     real,
  latency_p95     real,
  tokens_out_mean real,
  reasoning_mean  real,
  solved_bitmap   bytea,                     -- dev question ids solved (coverage)
  fit_a           real,                      -- 04 M10 fitted ceiling
  fit_tau         real,                      -- 04 M10 fitted difficulty scale
  updated_at      timestamptz not null default now(),
  primary key (arm_id, cluster_version, cluster_id)
);

create table arm_correlations (
  cluster_version integer not null,
  cluster_id      integer not null,
  arm_a           text not null,
  arm_b           text not null,
  rho             real not null,
  n               integer not null,
  updated_at      timestamptz not null default now(),
  primary key (cluster_version, cluster_id, arm_a, arm_b)
);

create table verifier_calibration (
  verifier   text not null,
  domain     text not null,
  tpr        real not null check (tpr between 0 and 1),
  fpr        real not null check (fpr between 0 and 1),
  n_pos      integer not null default 0,
  n_neg      integer not null default 0,
  updated_at timestamptz not null default now(),
  primary key (verifier, domain)
);

create table voc_gain_table (
  key        text primary key,               -- tier|domain|answer_type|p_bucket|agreement|action_type
  mean_gain  real not null,
  n          integer not null,
  updated_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------------------------
-- Skills
-- ---------------------------------------------------------------------------------------------
create table skills (
  id           text primary key,             -- 'sys:calculus', 'usr:<uuid>:my-skill', 'prj:<project>:name'
  name         text not null check (name ~ '^[a-z0-9]+(-[a-z0-9]+)*$' and char_length(name) <= 64),
  scope        text not null check (scope in ('system','org','user','project')),
  owner_id     uuid references profiles(id) on delete cascade,  -- null for system skills
  project_id   text references projects(id) on delete cascade,
  category     text not null,
  version      text not null,
  description  text not null check (char_length(description) <= 1024),
  metadata     jsonb not null default '{}'::jsonb,
  body_sha256  text not null,
  body_tokens  integer not null,
  storage_path text not null,
  embedding    halfvec(1536),
  tsv          tsvector generated always as (to_tsvector('simple', name || ' ' || description)) stored,
  enabled      boolean not null default true,
  updated_at   timestamptz not null default now()
);
create unique index skills_scope_name_owner_uidx on skills
  (scope, name, coalesce(owner_id, '00000000-0000-0000-0000-000000000000'::uuid), coalesce(project_id, ''));
create index skills_tsv_idx on skills using gin(tsv);
create index skills_embedding_idx on skills using hnsw (embedding halfvec_cosine_ops);

create table skill_usage (
  id             bigserial primary key,
  run_id         text not null references runs(id) on delete cascade,
  skill_id       text not null references skills(id) on delete cascade,
  shortlist_rank integer,
  loaded         boolean not null default false,
  preloaded      boolean not null default false,
  outcome        text,
  created_at     timestamptz not null default now()
);

-- ---------------------------------------------------------------------------------------------
-- MCP
-- ---------------------------------------------------------------------------------------------
create table mcp_servers (
  id         text primary key,
  owner_id   uuid not null references profiles(id) on delete cascade,
  name       text not null,
  url        text not null check (url like 'https://%'),
  auth_kind  text not null check (auth_kind in ('none','oauth','api_key')),
  status     text not null default 'connected' check (status in ('connected','needs_auth','error','disabled')),
  scopes     text[] not null default '{}',
  created_at timestamptz not null default now(),
  unique (owner_id, name)
);

create table mcp_credentials (
  server_id         text primary key references mcp_servers(id) on delete cascade,
  owner_id          uuid not null references profiles(id) on delete cascade,
  enc_access_token  bytea,
  enc_refresh_token bytea,
  expires_at        timestamptz,
  issuer            text,                    -- validated iss (mix-up defense)
  updated_at        timestamptz not null default now()
);

create table mcp_tool_pins (
  server_id   text not null references mcp_servers(id) on delete cascade,
  tool_name   text not null,
  sha256      text not null,                 -- hash of name + description + input schema
  status      text not null check (status in ('approved','changed','blocked')),
  approved_at timestamptz,
  primary key (server_id, tool_name)
);

-- ---------------------------------------------------------------------------------------------
-- Usage, budgets, feedback, audit
-- ---------------------------------------------------------------------------------------------
create table usage_ledger (
  id         bigserial primary key,
  owner_id   uuid not null references profiles(id) on delete cascade,
  run_id     text references runs(id) on delete set null,
  kind       text not null check (kind in ('llm','tool','embedding','sandbox','ocr','search','eval')),
  amount_usd numeric(12,6) not null,
  estimated  boolean not null default false,
  created_at timestamptz not null default now()
);
create index usage_ledger_owner_month_idx on usage_ledger(owner_id, created_at);

create table budgets (
  owner_id   uuid not null references profiles(id) on delete cascade,
  period     text not null check (period ~ '^[0-9]{6}$'),  -- yyyymm
  cap_usd    numeric(12,4) not null,
  spent_usd  numeric(12,6) not null default 0,
  updated_at timestamptz not null default now(),
  primary key (owner_id, period)
);

create table feedback (
  id         text primary key,
  owner_id   uuid not null references profiles(id) on delete cascade,
  run_id     text references runs(id) on delete cascade,
  message_id text references messages(id) on delete cascade,
  rating     smallint not null check (rating in (-1, 1)),
  reason     text check (reason in ('wrong','incomplete','unsafe','style','slow','expensive','other')),
  text       text check (char_length(text) <= 2000),
  created_at timestamptz not null default now()
);

create table audit_log (
  id         bigserial primary key,
  owner_id   uuid,
  actor      text not null,                  -- user | system | admin:<id>
  action     text not null,
  target     text,
  meta       jsonb not null default '{}'::jsonb,
  ip         inet,
  created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------------------------
-- Evaluation harness
-- ---------------------------------------------------------------------------------------------
create table eval_suites (
  id         text primary key,
  name       text not null,
  version    text not null,
  split      text not null check (split in ('dev','test','canary')),
  frozen     boolean not null default false,
  meta       jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create table eval_items (
  id        text primary key,
  suite_id  text not null references eval_suites(id) on delete cascade,
  input     jsonb not null,
  reference jsonb,                           -- gold answer or tests
  meta      jsonb not null default '{}'::jsonb
);

create table eval_runs (
  id         text primary key,
  suite_id   text not null references eval_suites(id),
  system     text not null,                  -- e.g. 'hive-open@v4.1', 'single:claude-opus-5.5'
  config     jsonb not null,
  seed       integer not null,
  status     text not null,
  cost_usd   numeric(12,6) not null default 0,
  started_at timestamptz,
  finished_at timestamptz
);

create table eval_results (
  run_id     text not null references eval_runs(id) on delete cascade,
  item_id    text not null references eval_items(id) on delete cascade,
  correct    boolean,
  score      real,
  cost_usd   numeric(12,6) not null,
  tokens     jsonb not null,
  latency_ms integer,
  trace_ref  text,
  primary key (run_id, item_id)
);

-- ---------------------------------------------------------------------------------------------
-- Row-level security
-- ---------------------------------------------------------------------------------------------
alter table profiles          enable row level security;
alter table projects          enable row level security;
alter table api_keys          enable row level security;
alter table chats             enable row level security;
alter table messages          enable row level security;
alter table runs              enable row level security;
alter table run_steps         enable row level security;
alter table run_plans         enable row level security;
alter table run_events        enable row level security;
alter table candidates        enable row level security;
alter table verifications     enable row level security;
alter table engine_decisions  enable row level security;
alter table bus_insights      enable row level security;
alter table llm_calls         enable row level security;
alter table tool_calls        enable row level security;
alter table files             enable row level security;
alter table file_pages        enable row level security;
alter table chunks            enable row level security;
alter table artifacts         enable row level security;
alter table artifact_versions enable row level security;
alter table shares            enable row level security;
alter table memory_facts      enable row level security;
alter table chat_ledgers      enable row level security;
alter table chat_summaries    enable row level security;
alter table skill_usage       enable row level security;
alter table mcp_servers       enable row level security;
alter table mcp_credentials   enable row level security;
alter table mcp_tool_pins     enable row level security;
alter table usage_ledger      enable row level security;
alter table budgets           enable row level security;
alter table feedback          enable row level security;

create policy own_profile on profiles for all using (id = app_uid()) with check (id = app_uid());

-- Tables with an owner_id column
create policy own_rows on projects       for all using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy own_rows on api_keys       for all using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy own_rows on chats          for all using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy own_rows on messages       for all using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy own_rows on runs           for all using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy own_rows on llm_calls      for select using (owner_id = app_uid());
create policy own_rows on files          for all using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy own_rows on chunks         for all using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy own_rows on artifacts      for all using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy own_rows on shares         for all using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy own_rows on memory_facts   for all using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy own_rows on chat_ledgers   for all using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy own_rows on chat_summaries for all using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy own_rows on mcp_servers    for all using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy own_rows on mcp_credentials for all using (owner_id = app_uid()) with check (owner_id = app_uid());
create policy own_rows on usage_ledger   for select using (owner_id = app_uid());
create policy own_rows on budgets        for select using (owner_id = app_uid());
create policy own_rows on feedback       for all using (owner_id = app_uid()) with check (owner_id = app_uid());

-- Tables reached through a parent row
create policy via_run on run_steps        for all using (exists (select 1 from runs r where r.id = run_id and r.owner_id = app_uid()));
create policy via_run on run_plans        for all using (exists (select 1 from runs r where r.id = run_id and r.owner_id = app_uid()));
create policy via_run on run_events       for select using (exists (select 1 from runs r where r.id = run_id and r.owner_id = app_uid()));
create policy via_run on candidates       for select using (exists (select 1 from runs r where r.id = run_id and r.owner_id = app_uid()));
create policy via_run on verifications    for select using (exists (select 1 from runs r where r.id = run_id and r.owner_id = app_uid()));
create policy via_run on engine_decisions for select using (exists (select 1 from runs r where r.id = run_id and r.owner_id = app_uid()));
create policy via_run on bus_insights     for select using (exists (select 1 from runs r where r.id = run_id and r.owner_id = app_uid()));
create policy via_run on tool_calls       for select using (exists (select 1 from runs r where r.id = run_id and r.owner_id = app_uid()));
create policy via_run on skill_usage      for select using (exists (select 1 from runs r where r.id = run_id and r.owner_id = app_uid()));
create policy via_artifact on artifact_versions for all
  using (exists (select 1 from artifacts a where a.id = artifact_id and a.owner_id = app_uid()));
create policy via_server on mcp_tool_pins for all
  using (exists (select 1 from mcp_servers s where s.id = server_id and s.owner_id = app_uid()));
-- A user may read parsed pages only for files they own (content-addressed sharing without leaking).
create policy via_file on file_pages for select
  using (exists (select 1 from files f where f.sha256 = file_sha256 and f.owner_id = app_uid()));

-- ---------------------------------------------------------------------------------------------
-- Helpful views
-- ---------------------------------------------------------------------------------------------
create view monthly_usage as
  select owner_id, to_char(created_at at time zone 'UTC', 'YYYYMM') as period,
         sum(amount_usd) as usd, bool_or(estimated) as has_estimates
  from usage_ledger group by 1, 2;

create view run_cost_by_role as
  select run_id, role, count(*) as calls, sum(cost_usd) as usd,
         sum(input_tokens) as input_tokens, sum(cached_tokens) as cached_tokens,
         sum(output_tokens) as output_tokens, sum(reasoning_tokens) as reasoning_tokens
  from llm_calls group by run_id, role;
