-- SK ADS REVENUE PRO MAX — Supabase PostgreSQL schema
-- Run once in Supabase SQL Editor. Backend connects via direct/pooler Postgres
-- connection (DATABASE_URL) which bypasses RLS; RLS is enabled with NO anon
-- policies so the public anon key can read/write nothing.
create extension if not exists pgcrypto;

create table if not exists users (
  id uuid primary key default gen_random_uuid(),
  telegram_id bigint unique not null,
  username text, first_name text, last_name text, language_code text,
  referral_code text unique not null,
  referred_by uuid references users(id) on delete set null,
  is_blocked boolean not null default false,
  last_seen_at timestamptz not null default now(),
  created_at timestamptz not null default now()
);
create table if not exists wallets (
  user_id uuid primary key references users(id) on delete cascade,
  available_coins bigint not null default 0 check (available_coins >= 0),
  pending_coins   bigint not null default 0 check (pending_coins >= 0),
  total_earned_coins bigint not null default 0 check (total_earned_coins >= 0),
  total_withdrawn_coins bigint not null default 0 check (total_withdrawn_coins >= 0),
  updated_at timestamptz not null default now()
);
-- Immutable ledger: one row per money movement. Never updated/deleted.
create table if not exists transactions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references users(id) on delete cascade,
  type text not null,               -- ad_reward|checkin|referral_reward|withdrawal_hold|withdrawal_refund|withdrawal_paid|admin_adjust
  amount_coins bigint not null,     -- signed: + credit, - debit
  balance_after bigint not null,
  reference text,                   -- ymid / withdrawal id / etc.
  note text,
  created_at timestamptz not null default now()
);
create index if not exists idx_tx_user_time on transactions(user_id, created_at desc);
create or replace function forbid_ledger_change() returns trigger as $$
begin raise exception 'transactions ledger is immutable'; end $$ language plpgsql;
drop trigger if exists trg_ledger_immutable on transactions;
create trigger trg_ledger_immutable before update or delete on transactions
  for each row execute function forbid_ledger_change();

create table if not exists ad_providers (
  id text primary key,              -- 'monetag'
  name text not null,
  enabled boolean not null default false,
  config jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);
insert into ad_providers(id,name,enabled) values ('monetag','Monetag',false)
  on conflict (id) do nothing;

create table if not exists ad_events (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references users(id) on delete cascade,
  provider text not null references ad_providers(id),
  ymid text unique not null,        -- unique per ad show; credit once per ymid
  status text not null default 'pending', -- pending|credited|non_valued|expired
  reward_event_type text,
  event_type text,
  estimated_price numeric(12,7),
  zone_id text, sub_zone_id text, request_var text,
  reward_coins bigint not null default 0,
  created_at timestamptz not null default now(),
  credited_at timestamptz
);
create index if not exists idx_ad_user_time on ad_events(user_id, created_at desc);

create table if not exists referrals (
  id uuid primary key default gen_random_uuid(),
  referrer_id uuid not null references users(id) on delete cascade,
  referred_id uuid unique not null references users(id) on delete cascade,
  qualified_at timestamptz,
  reward_coins bigint not null default 0,
  reward_paid_at timestamptz,
  created_at timestamptz not null default now(),
  check (referrer_id <> referred_id)
);
create table if not exists daily_checkins (
  user_id uuid not null references users(id) on delete cascade,
  checkin_date date not null,       -- Asia/Kolkata calendar date
  coins bigint not null,
  created_at timestamptz not null default now(),
  primary key (user_id, checkin_date)
);
create table if not exists withdrawal_requests (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references users(id) on delete cascade,
  coins bigint not null check (coins > 0),
  amount_inr numeric(12,2) not null check (amount_inr > 0),
  upi_id text not null,
  method text not null default 'manual',   -- manual|razorpayx
  status text not null default 'pending',  -- pending|approved|rejected|processing|paid|failed
  reject_reason text, utr_reference text,
  provider_payout_id text unique,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists idx_wd_status on withdrawal_requests(status, created_at);
create table if not exists payment_records (
  id uuid primary key default gen_random_uuid(),
  withdrawal_id uuid not null references withdrawal_requests(id) on delete cascade,
  provider text not null, provider_ref text, status text not null,
  amount_inr numeric(12,2), raw jsonb, created_at timestamptz not null default now()
);
create table if not exists reward_settings (
  id int primary key check (id = 1),
  ad_reward_coins bigint not null default 10,
  daily_ad_limit int not null default 50,
  ad_cooldown_seconds int not null default 15,
  checkin_coins bigint not null default 5,
  referral_reward_coins bigint not null default 50,
  min_withdraw_coins bigint not null default 1000,
  coins_per_inr numeric(12,2) not null default 100,
  payment_mode text not null default 'manual' check (payment_mode in ('manual','auto')),
  updated_at timestamptz not null default now()
);
insert into reward_settings(id) values (1) on conflict (id) do nothing;

create table if not exists admin_users (
  id uuid primary key default gen_random_uuid(),
  username text unique not null,
  password_hash text not null,      -- pbkdf2_sha256$iters$salt$hash
  created_at timestamptz not null default now()
);
create table if not exists audit_logs (
  id uuid primary key default gen_random_uuid(),
  actor text not null, action text not null, detail jsonb,
  created_at timestamptz not null default now()
);
create table if not exists webhook_events (
  id uuid primary key default gen_random_uuid(),
  provider text not null, event_key text not null, raw jsonb,
  created_at timestamptz not null default now(),
  unique (provider, event_key)
);
-- RLS: on everywhere, no anon/authenticated policies => public keys get nothing.
do $$ declare t text; begin
  foreach t in array array['users','wallets','transactions','ad_events','ad_providers',
    'referrals','withdrawal_requests','payment_records','daily_checkins',
    'reward_settings','admin_users','audit_logs','webhook_events']
  loop execute format('alter table %I enable row level security', t); end loop;
end $$;
