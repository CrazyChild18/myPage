-- ============================================================================
-- VoyagePlanner · Schema v4（2026-12-19）
-- 2.1 费用：自定义分类、其他消费桶、项目费用关联；账号密码登录字段。
-- 在 schema-v3 基础上增量升级，可重复执行前先检查版本，由 database.py 控制只跑一次。
-- ============================================================================

-- 账号密码登录（A5）。手机号仍用 users.phone；username 可选。
ALTER TABLE users ADD COLUMN IF NOT EXISTS username text;
ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash text;
CREATE UNIQUE INDEX IF NOT EXISTS users_username_key
    ON users (username) WHERE username IS NOT NULL AND deleted_at IS NULL;

-- 每行程一套费用分类。key 用于识别默认六类（改名不影响），自定义分类 key 为 NULL。
CREATE TABLE IF NOT EXISTS expense_categories (
    id          text PRIMARY KEY,
    trip_id     text NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    key         text,
    name        text NOT NULL,
    sort_order  integer NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    deleted_at  timestamptz,
    revision    bigint NOT NULL DEFAULT nextval('global_change_seq')
);
CREATE UNIQUE INDEX IF NOT EXISTS expense_categories_trip_key
    ON expense_categories (trip_id, key)
    WHERE key IS NOT NULL AND deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS expense_categories_trip_order
    ON expense_categories (trip_id, sort_order, created_at);

-- 每行程的隐藏默认“其他消费”桶（key='other'）。后续可扩展更多桶。
CREATE TABLE IF NOT EXISTS expense_buckets (
    id          text PRIMARY KEY,
    trip_id     text NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    key         text NOT NULL,
    name        text NOT NULL,
    is_system   boolean NOT NULL DEFAULT false,
    hidden      boolean NOT NULL DEFAULT false,
    sort_order  integer NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    deleted_at  timestamptz,
    revision    bigint NOT NULL DEFAULT nextval('global_change_seq')
);
CREATE UNIQUE INDEX IF NOT EXISTS expense_buckets_trip_key
    ON expense_buckets (trip_id, key)
    WHERE deleted_at IS NULL;

-- 费用：保留旧 category 枚举列做兼容，新逻辑以 category_id 为准。
ALTER TABLE expenses ADD COLUMN IF NOT EXISTS category_id text
    REFERENCES expense_categories(id) ON DELETE SET NULL;
ALTER TABLE expenses ADD COLUMN IF NOT EXISTS bucket_id text
    REFERENCES expense_buckets(id) ON DELETE SET NULL;
ALTER TABLE expenses ADD COLUMN IF NOT EXISTS item_type text;
ALTER TABLE expenses ADD COLUMN IF NOT EXISTS item_id text;
CREATE INDEX IF NOT EXISTS expenses_category_idx
    ON expenses (trip_id, category_id) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS expenses_bucket_idx
    ON expenses (trip_id, bucket_id) WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS expenses_item_key
    ON expenses (trip_id, item_type, item_id)
    WHERE item_id IS NOT NULL AND deleted_at IS NULL;

-- 汇率缓存（Frankfurter / open.er-api 失败或离线时用；不参与同步）。
CREATE TABLE IF NOT EXISTS exchange_rate_cache (
    cache_key       text PRIMARY KEY,
    base_currency   char(3) NOT NULL,
    quote_currency  char(3) NOT NULL,
    rate_date       date NOT NULL,
    rate            numeric(14,6) NOT NULL CHECK (rate > 0),
    source          text NOT NULL DEFAULT '',
    fetched_at      timestamptz NOT NULL DEFAULT now(),
    expires_at      timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS exchange_rate_cache_expires_idx
    ON exchange_rate_cache (expires_at);

-- 新表挂 revision 触发器（迁移只跑一次，直接重建触发器即可）。
DROP TRIGGER IF EXISTS trg_expense_categories_revision ON expense_categories;
CREATE TRIGGER trg_expense_categories_revision
    BEFORE INSERT OR UPDATE ON expense_categories
    FOR EACH ROW EXECUTE FUNCTION bump_revision();
DROP TRIGGER IF EXISTS trg_expense_buckets_revision ON expense_buckets;
CREATE TRIGGER trg_expense_buckets_revision
    BEFORE INSERT OR UPDATE ON expense_buckets
    FOR EACH ROW EXECUTE FUNCTION bump_revision();

-- 为已有行程补默认六类与“其他消费”桶。
INSERT INTO expense_categories (id, trip_id, key, name, sort_order)
SELECT
    'cat-' || substr(md5(t.id || ':' || v.key), 1, 12),
    t.id,
    v.key,
    v.name,
    v.sort_order
FROM trips t
CROSS JOIN (VALUES
    ('accommodation', '住宿', 10),
    ('transport', '交通', 20),
    ('food', '餐饮', 30),
    ('ticket', '门票', 40),
    ('shopping', '购物', 50),
    ('other', '其他', 60)
) AS v(key, name, sort_order)
WHERE t.deleted_at IS NULL
  AND NOT EXISTS (
      SELECT 1 FROM expense_categories c
      WHERE c.trip_id = t.id AND c.key = v.key AND c.deleted_at IS NULL
  );

INSERT INTO expense_buckets (id, trip_id, key, name, is_system, hidden, sort_order)
SELECT
    'bucket-' || substr(md5(t.id || ':other'), 1, 12),
    t.id,
    'other',
    '其他消费',
    true,
    true,
    10
FROM trips t
WHERE t.deleted_at IS NULL
  AND NOT EXISTS (
      SELECT 1 FROM expense_buckets b
      WHERE b.trip_id = t.id AND b.key = 'other' AND b.deleted_at IS NULL
  );

-- 把旧的 category 枚举映射到新分类；旧住宿费用按 stay 关联到项目。
UPDATE expenses e
SET category_id = c.id
FROM expense_categories c
WHERE e.trip_id = c.trip_id
  AND e.category = c.key
  AND c.deleted_at IS NULL
  AND e.category_id IS NULL;

UPDATE expenses
SET item_type = 'stay', item_id = stay_id
WHERE stay_id IS NOT NULL AND item_id IS NULL;

UPDATE expenses
SET item_type = 'node', item_id = node_id
WHERE node_id IS NOT NULL AND item_id IS NULL AND stay_id IS NULL;

UPDATE expenses e
SET bucket_id = b.id
FROM expense_buckets b
WHERE e.trip_id = b.trip_id
  AND b.key = 'other'
  AND b.deleted_at IS NULL
  AND e.item_id IS NULL
  AND e.bucket_id IS NULL;
