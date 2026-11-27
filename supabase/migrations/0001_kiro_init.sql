-- Kiro schema for Supabase Postgres.
-- Mirrors backend/kiro/db/schema.py and adds what SQLite can't enforce:
--   * append-only entries / entry_items (only active → superseded|voided status moves allowed)
--   * stock and udhaar exposed as views derived from active entries (never stored)
--   * row-level security: a shop's rows are visible only to members of that shop
-- Apply with:  supabase db push   (or psql "$DATABASE_URL" -f this file)

create table if not exists shops (
  id          text primary key,
  name        text not null,
  language    text not null default 'hinglish'
              check (language in ('hinglish','hindi','english','tamil','bengali')),
  created_at  timestamptz not null default now()
);

-- who may act for a shop (owner, helpers); auth.uid() comes from Supabase Auth
create table if not exists shop_members (
  shop_id  text not null references shops(id) on delete cascade,
  user_id  uuid not null,
  role     text not null default 'owner' check (role in ('owner','helper')),
  primary key (shop_id, user_id)
);

create table if not exists products (
  id                   text primary key,
  shop_id              text not null references shops(id),
  name                 text not null,
  aliases              jsonb not null default '[]'::jsonb,
  unit                 text not null default 'packet' check (unit in ('packet','kg','piece','litre')),
  price                double precision check (price is null or price >= 0),
  low_stock_threshold  double precision not null default 5,
  created_at           timestamptz not null default now()
);

create table if not exists customers (
  id          text primary key,
  shop_id     text not null references shops(id),
  name        text not null,
  aliases     jsonb not null default '[]'::jsonb,
  phone       text,
  created_at  timestamptz not null default now()
);

-- transcript + confidence only. There is deliberately no audio column.
create table if not exists utterances (
  id          text primary key,
  shop_id     text not null references shops(id),
  mode        text not null check (mode in ('command','counter')),
  trigger     text,
  speaker     text,
  transcript  text not null,
  normalized  text,
  confidence  double precision not null check (confidence between 0 and 1),
  intent      text,
  outcome     text,
  created_at  timestamptz not null default now()
);

create table if not exists entries (
  id               text primary key,
  shop_id          text not null references shops(id),
  type             text not null check (type in ('opening','stock_in','sale','payment','void')),
  status           text not null default 'active' check (status in ('active','superseded','voided')),
  payment_mode     text check (payment_mode in ('cash','upi','udhaar')),
  customer_id      text references customers(id),
  total            double precision not null default 0 check (total >= 0),
  amends_entry_id  text references entries(id),
  source           text not null default 'command' check (source in ('command','counter','manual','offline')),
  utterance_id     text references utterances(id),
  created_at       timestamptz not null default now(),
  check (payment_mode <> 'udhaar' or customer_id is not null),
  check (type <> 'payment' or (customer_id is not null and total > 0))
);
create index if not exists ix_entries_shop_created on entries (shop_id, created_at desc);
create index if not exists ix_entries_amends on entries (amends_entry_id);

create table if not exists entry_items (
  id          text primary key,
  entry_id    text not null references entries(id),
  product_id  text not null references products(id),
  qty         double precision not null check (qty > 0),
  unit        text not null,
  unit_price  double precision not null default 0 check (unit_price >= 0),
  line_total  double precision not null default 0
);
create index if not exists ix_entry_items_entry on entry_items (entry_id);

create table if not exists check_items (
  id          text primary key,
  shop_id     text not null references shops(id),
  transcript  text not null,
  reason      text not null,
  card        jsonb,
  status      text not null default 'open' check (status in ('open','approved','dismissed')),
  created_at  timestamptz not null default now()
);

create table if not exists audit_log (
  id          text primary key,
  shop_id     text not null,
  actor       text not null,
  tool        text not null,
  args        jsonb,
  ok          text not null,
  detail      text,
  created_at  timestamptz not null default now()
);

-- ---------------------------------------------------------------- append-only
create or replace function kiro_entries_guard() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'entries are append-only: insert a void entry instead of deleting';
  end if;
  -- the only permitted update: active → superseded | voided, nothing else may change
  if old.status = 'active' and new.status in ('superseded','voided')
     and (to_jsonb(new) - 'status') = (to_jsonb(old) - 'status') then
    return new;
  end if;
  raise exception 'entries are append-only: insert an amending entry instead of updating';
end $$;

drop trigger if exists entries_append_only on entries;
create trigger entries_append_only before update or delete on entries
  for each row execute function kiro_entries_guard();

create or replace function kiro_items_guard() returns trigger language plpgsql as $$
begin
  raise exception 'entry_items are append-only';
end $$;

drop trigger if exists entry_items_append_only on entry_items;
create trigger entry_items_append_only before update or delete on entry_items
  for each row execute function kiro_items_guard();

drop trigger if exists audit_append_only on audit_log;
create trigger audit_append_only before update or delete on audit_log
  for each row execute function kiro_items_guard();

-- -------------------------------------------------- derived balances (views)
create or replace view product_stock with (security_invoker = true) as
select p.shop_id, p.id as product_id, p.name, p.unit, p.low_stock_threshold,
       coalesce(sum(case e.type when 'sale' then -i.qty when 'stock_in' then i.qty when 'opening' then i.qty else 0 end), 0) as stock
from products p
left join entry_items i on i.product_id = p.id
left join entries e on e.id = i.entry_id and e.status = 'active'
group by p.shop_id, p.id, p.name, p.unit, p.low_stock_threshold;

create or replace view customer_udhaar with (security_invoker = true) as
select c.shop_id, c.id as customer_id, c.name,
       coalesce(sum(case when e.type = 'sale' and e.payment_mode = 'udhaar' then e.total
                         when e.type = 'payment' then -e.total else 0 end), 0) as balance
from customers c
left join entries e on e.customer_id = c.id and e.status = 'active'
group by c.shop_id, c.id, c.name;

-- ------------------------------------------------------- row-level security
create or replace function kiro_is_member(s text) returns boolean language sql stable security definer
set search_path = public as $$
  select exists (select 1 from shop_members m where m.shop_id = s and m.user_id = auth.uid())
$$;

alter table shops        enable row level security;
alter table shop_members enable row level security;
alter table products     enable row level security;
alter table customers    enable row level security;
alter table utterances   enable row level security;
alter table entries      enable row level security;
alter table entry_items  enable row level security;
alter table check_items  enable row level security;
alter table audit_log    enable row level security;

create policy shops_member_read   on shops        for select using (kiro_is_member(id));
create policy members_self_read   on shop_members for select using (user_id = auth.uid());
create policy products_member     on products     for all    using (kiro_is_member(shop_id)) with check (kiro_is_member(shop_id));
create policy customers_member    on customers    for all    using (kiro_is_member(shop_id)) with check (kiro_is_member(shop_id));
create policy utterances_member   on utterances   for all    using (kiro_is_member(shop_id)) with check (kiro_is_member(shop_id));
create policy entries_member_read on entries      for select using (kiro_is_member(shop_id));
create policy entries_member_add  on entries      for insert with check (kiro_is_member(shop_id));
create policy entries_member_mark on entries      for update using (kiro_is_member(shop_id));  -- trigger limits what can change
create policy items_member_read   on entry_items  for select using (exists (select 1 from entries e where e.id = entry_id and kiro_is_member(e.shop_id)));
create policy items_member_add    on entry_items  for insert with check (exists (select 1 from entries e where e.id = entry_id and kiro_is_member(e.shop_id)));
create policy checks_member       on check_items  for all    using (kiro_is_member(shop_id)) with check (kiro_is_member(shop_id));
create policy audit_member_read   on audit_log    for select using (kiro_is_member(shop_id));
-- The Kiro backend connects with the service role (bypasses RLS) and enforces shop scoping itself;
-- these policies protect direct client access (e.g. a future owner dashboard on supabase-js).
