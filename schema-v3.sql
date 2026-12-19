-- ============================================================================
-- VoyagePlanner · Schema v3 目标设计（评审稿）
-- 目标数据库：PostgreSQL 18（现有 postgres:18.4-alpine3.24 可原样运行）
--
-- 设计约定
--   1. 主键用 text（ULID/UUID，可由客户端先生成，离线/多端协作友好）；
--      trips 另保留业务唯一键 slug（仍可中文，但只用于拼链接，不做外键）。
--   2. 公共列：created_at / updated_at / deleted_at / revision（缓存表除外）。
--   3. revision 由全局序列 global_change_seq 分配：
--        - 多端同步游标：GET /api/sync?since=<revision>
--        - 乐观锁：UPDATE ... WHERE id = :id AND revision = :expected
--      因为序列全局递增，客户端只要记住一个整数就能增量拉取所有相关行的变化。
--   4. 业务删除一律软删除（deleted_at），ON DELETE CASCADE 只用于物理清理。
--   5. 枚举用 text + CHECK（PG 的 ENUM 迁移麻烦，text 更易演进）。
--   6. 真正的空值用 NULL（日期、时间、FK、坐标、数值）；
--      短的可选文本用 NOT NULL DEFAULT ''，让接口少判空。
--   7. 价格金额一律 numeric，货币用 ISO 4217 三位码 + 汇率。
--   8. 时间点用下面两种之一：
--        timestamptz —— 绝对时刻（提醒时间、确认时间、审计时间）
--        date/time + timezone(IANA) —— 行程里的“当地时间”（跨时区行程必须这样存）
--
-- 与 v2 的改动对应关系见文末《BOOTSTRAP / 迁移清单》注释。
-- ============================================================================


-- ============================================================================
-- 0. 公共设施：全局变更序列 + 自动维护 revision/updated_at 的触发器函数
-- ============================================================================

CREATE SEQUENCE IF NOT EXISTS global_change_seq;

CREATE OR REPLACE FUNCTION bump_revision() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.revision := nextval('global_change_seq');
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

-- 说明：所有带 revision 的表都会挂 BEFORE INSERT OR UPDATE 触发器（见文件末尾）。
-- 写入方不需要手动填 revision/updated_at；软删除也是一次 UPDATE，自动获得新 revision。


-- ============================================================================
-- 1. 身份与账号
-- ============================================================================

CREATE TABLE users (
    id            text PRIMARY KEY,
    nickname      text NOT NULL DEFAULT '',
    avatar_url    text NOT NULL DEFAULT '',
    phone         text,                                   -- 唯一性由下方部分索引保证
    -- 账号状态：新注册默认 pending，由管理员（is_admin）授权后改为 active
    status        text NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending','active','disabled')),
    is_admin      boolean NOT NULL DEFAULT false,
    last_login_at timestamptz,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    deleted_at    timestamptz,
    revision      bigint NOT NULL DEFAULT nextval('global_change_seq')
);
CREATE UNIQUE INDEX users_phone_key ON users (phone) WHERE phone IS NOT NULL;

-- 第三方身份（微信小程序 openid、公众号网页 unionid、手机号、邮箱等）
-- 一个 user 可以有多个身份；小程序/H5/App 登录时按 (provider, provider_user_id) 找 user。
CREATE TABLE user_identities (
    id                text PRIMARY KEY,
    user_id           text NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider          text NOT NULL CHECK (provider IN ('wechat','phone','email','apple')),
    provider_user_id  text NOT NULL,
    union_id          text,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    deleted_at        timestamptz,
    revision          bigint NOT NULL DEFAULT nextval('global_change_seq')
);
CREATE UNIQUE INDEX user_identities_provider_uid_key
    ON user_identities (provider, provider_user_id) WHERE deleted_at IS NULL;
CREATE INDEX user_identities_user_idx ON user_identities (user_id);


-- ============================================================================
-- 1.5 地图供应商字典（以后加供应商 = INSERT 一行，不需要改表结构）
-- ============================================================================

CREATE TABLE map_providers (
    id            text PRIMARY KEY,        -- amap / google / tencent / apple / baidu / manual
    label         text NOT NULL,
    coord_system  text NOT NULL DEFAULT 'wgs84'
                  CHECK (coord_system IN ('wgs84','gcj02','bd09')),
    region        text NOT NULL DEFAULT 'both'
                  CHECK (region IN ('domestic','overseas','both')),
    is_enabled    boolean NOT NULL DEFAULT true,
    sort_order    integer NOT NULL DEFAULT 0,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

INSERT INTO map_providers (id, label, coord_system, region, sort_order) VALUES
    ('amap',    '高德地图',    'gcj02', 'domestic', 10),
    ('google',  'Google Maps', 'wgs84', 'overseas', 20),
    ('tencent', '腾讯地图',    'gcj02', 'domestic', 30),
    ('apple',   'Apple 地图',  'wgs84', 'both',     40),
    ('baidu',   '百度地图',    'bd09',  'domestic', 50),
    ('manual',  '手动坐标',    'wgs84', 'both',     90);


-- ============================================================================
-- 2. 行程（聚合根）
-- ============================================================================

CREATE TABLE trips (
    id                      text PRIMARY KEY,
    slug                    text NOT NULL,                -- 链接用，如 iceland-2026 / 大连3日游-b546a0
    owner_id                text NOT NULL REFERENCES users(id),
    title                   text NOT NULL,
    subtitle                text NOT NULL DEFAULT '',
    summary                 text NOT NULL DEFAULT '',
    origin                  text NOT NULL DEFAULT '',
    car                     text NOT NULL DEFAULT '',
    travelers               integer NOT NULL DEFAULT 1 CHECK (travelers >= 0),
    cover_attachment_id     text,                         -- 封面图（FK 在文件末尾补）
    start_date              date,
    end_date                date,
    timezone                text NOT NULL DEFAULT 'Asia/Shanghai',  -- IANA，节点没写时继承
    trip_region             text NOT NULL DEFAULT 'overseas'
                            CHECK (trip_region IN ('domestic','overseas')),
    map_provider            text NOT NULL DEFAULT 'google' REFERENCES map_providers(id),
    coord_system            text NOT NULL DEFAULT 'wgs84'
                            CHECK (coord_system IN ('wgs84','gcj02','bd09')),
    status                  text NOT NULL DEFAULT 'planning'
                            CHECK (status IN ('planning','upcoming','ongoing','completed','archived')),
    visibility              text NOT NULL DEFAULT 'private'
                            CHECK (visibility IN ('private','members','link','public')),
    is_template             boolean NOT NULL DEFAULT false,
    published_at            timestamptz,                  -- 设为公共模板的时间（用于“最新模板”排序）
    template_source_trip_id text REFERENCES trips(id),
    created_at              timestamptz NOT NULL DEFAULT now(),
    updated_at              timestamptz NOT NULL DEFAULT now(),
    deleted_at              timestamptz,
    revision                bigint NOT NULL DEFAULT nextval('global_change_seq'),
    CHECK (end_date IS NULL OR start_date IS NULL OR end_date >= start_date)
);

-- slug 在同一库内唯一（软删除后释放）；不再作为子表外键
CREATE UNIQUE INDEX trips_slug_key ON trips (slug) WHERE deleted_at IS NULL;
CREATE INDEX trips_owner_idx ON trips (owner_id);
CREATE INDEX trips_template_idx ON trips (is_template) WHERE is_template;
CREATE INDEX trips_public_template_idx
    ON trips (published_at DESC) WHERE is_template AND visibility = 'public' AND deleted_at IS NULL;

-- 变化（相对 v2）：
--   travelers 保留（“计划同行人数”，与实际注册成员数可以不同）。
--   accommodations → 废弃（改由 stays/lodgings 派生）。
--   car_image_url → 迁移到 attachments 后删除。
--   date 从 text 改 date；加 owner_id / timezone / status / visibility / 模板字段 / 审计列。
--   slug 保留但降级为业务键。


-- ============================================================================
-- 3. 行程成员 & 邀请链接（多人协作）
-- ============================================================================

-- 取代 v2 的 checklist_members：v2 的“成员”其实只服务清单，没有账号概念。
-- 现在所有“属于这个行程的人”都是一条 trip_members，账号可空 = 还没认领。
CREATE TABLE trip_members (
    id            text PRIMARY KEY,
    trip_id       text NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    user_id       text REFERENCES users(id),              -- NULL = 未注册/未认领的占位成员
    name          text NOT NULL DEFAULT '',
    avatar_url    text NOT NULL DEFAULT '',
    avatar_color  text NOT NULL DEFAULT '#4f46e5',
    role          text NOT NULL DEFAULT 'viewer'
                  CHECK (role IN ('owner','editor','viewer')),
    state         text NOT NULL DEFAULT 'active'
                  CHECK (state IN ('invited','active','left')),
    sort_order    integer NOT NULL DEFAULT 0,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    deleted_at    timestamptz,
    revision      bigint NOT NULL DEFAULT nextval('global_change_seq')
);
CREATE INDEX trip_members_trip_idx ON trip_members (trip_id, sort_order);
-- 一个行程最多一个 owner，且一个 user 在一个行程里只能出现一次
CREATE UNIQUE INDEX trip_members_one_owner_idx
    ON trip_members (trip_id) WHERE role = 'owner' AND deleted_at IS NULL;
CREATE UNIQUE INDEX trip_members_user_key
    ON trip_members (trip_id, user_id) WHERE user_id IS NOT NULL AND deleted_at IS NULL;

-- 邀请/分享链接（微信里转发的链接指到这里）
CREATE TABLE trip_access_links (
    id                   text PRIMARY KEY,
    trip_id              text NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    token                text NOT NULL,                   -- 随机串，放 URL
    kind                 text NOT NULL CHECK (kind IN ('invite','share')),
    role                 text NOT NULL DEFAULT 'viewer'
                         CHECK (role IN ('editor','viewer')),
    expires_at           timestamptz,
    max_uses             integer,
    used_count           integer NOT NULL DEFAULT 0,
    created_by_member_id text REFERENCES trip_members(id),
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now(),
    deleted_at           timestamptz,
    revision             bigint NOT NULL DEFAULT nextval('global_change_seq')
);
CREATE UNIQUE INDEX trip_access_links_token_key ON trip_access_links (token);
CREATE INDEX trip_access_links_trip_idx ON trip_access_links (trip_id);


-- ============================================================================
-- 4. 地点：住宿（lodgings → stays）与行程节点（nodes）
-- ============================================================================

-- 住宿“地点实体”：酒店/民宿/露营地。v2 已存在，保留。
CREATE TABLE lodgings (
    id                   text PRIMARY KEY,
    trip_id              text NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    name                 text NOT NULL,
    address              text NOT NULL DEFAULT '',
    city                 text NOT NULL DEFAULT '',
    lat                  double precision NOT NULL CHECK (lat BETWEEN -90 AND 90),
    lng                  double precision NOT NULL CHECK (lng BETWEEN -180 AND 180),
    timezone             text,                            -- NULL 则继承 trips.timezone
    notes                text NOT NULL DEFAULT '',
    place_provider       text REFERENCES map_providers(id),
    provider_place_id    text,
    coord_system         text NOT NULL DEFAULT 'wgs84'
                         CHECK (coord_system IN ('wgs84','gcj02','bd09')),
    cover_attachment_id  text,                            -- FK 文件末尾补
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now(),
    deleted_at           timestamptz,
    revision             bigint NOT NULL DEFAULT nextval('global_change_seq')
);
CREATE INDEX lodgings_trip_idx ON lodgings (trip_id);

-- 一次入住（“哪天住哪、几点到几点”）。取代 v2 的 stays（其 check_in_day/price 等字段有重复）。
CREATE TABLE stays (
    id                text PRIMARY KEY,
    trip_id           text NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    lodging_id        text NOT NULL REFERENCES lodgings(id) ON DELETE CASCADE,
    check_in_date     date NOT NULL,
    check_in_time     time NOT NULL,
    check_out_date    date NOT NULL,
    check_out_time    time NOT NULL,
    timezone          text,
    guests            integer CHECK (guests IS NULL OR guests > 0),
    room_type         text NOT NULL DEFAULT '',
    booking_site      text NOT NULL DEFAULT '',
    reservation_no    text NOT NULL DEFAULT '',
    status            text NOT NULL DEFAULT 'planned'
                      CHECK (status IN ('planned','checked_in','checked_out','cancelled')),
    notes             text NOT NULL DEFAULT '',
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    deleted_at        timestamptz,
    revision          bigint NOT NULL DEFAULT nextval('global_change_seq'),
    CHECK (
        check_out_date > check_in_date
        OR (check_out_date = check_in_date AND check_out_time > check_in_time)
    )
);
CREATE INDEX stays_trip_dates_idx ON stays (trip_id, check_in_date, check_out_date);

-- 行程节点/活动。v2 叫 nodes，字段从 40 列收窄，并清掉 arrivals 冗余。
-- 注意：v2 的 nodes.type='hotel'（10 行）在 v3 取消——住宿只由 stays 表达。
-- 迁移时这些行要么映射成 lodging+stay，要么降级为 activity。
CREATE TABLE nodes (
    id                            text PRIMARY KEY,
    trip_id                       text NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    title                         text NOT NULL,
    description                   text NOT NULL DEFAULT '',
    type                          text NOT NULL CHECK (type IN ('activity','transport')),
    activity_subtype              text CHECK (activity_subtype IN
                                  ('sightseeing','meal','shopping','leisure','tour',
                                   'ticketed_event','layover','errand','buffer','other')),
    start_date                    date,
    start_time                    time,
    end_date                      date,
    end_time                      time,
    timezone                      text,                   -- NULL 则继承 trips.timezone
    city                          text NOT NULL DEFAULT '',
    address                       text NOT NULL DEFAULT '',
    lat                           double precision CHECK (lat BETWEEN -90 AND 90),
    lng                           double precision CHECK (lng BETWEEN -180 AND 180),
    place_provider                text REFERENCES map_providers(id),
    provider_place_id             text,
    coord_system                  text NOT NULL DEFAULT 'wgs84'
                                  CHECK (coord_system IN ('wgs84','gcj02','bd09')),
    status                        text NOT NULL DEFAULT 'planned'
                                  CHECK (status IN ('planned','ongoing','completed','unscheduled','cancelled')),
    cover_attachment_id           text,                   -- FK 文件末尾补
    -- 交通类字段（仅 type='transport' 有意义，其他类型为 NULL）
    transport_mode                text CHECK (transport_mode IN
                                  ('flight','high_speed_rail','train','car','bus','subway','ferry','other')),
    service_number                text,
    departure_place               text,
    departure_lat                 double precision CHECK (departure_lat BETWEEN -90 AND 90),
    departure_lng                 double precision CHECK (departure_lng BETWEEN -180 AND 180),
    departure_provider            text REFERENCES map_providers(id),
    departure_provider_place_id   text,
    departure_timezone            text,
    arrival_date                  date,
    arrival_time                  time,
    arrival_place                 text,
    arrival_lat                   double precision CHECK (arrival_lat BETWEEN -90 AND 90),
    arrival_lng                   double precision CHECK (arrival_lng BETWEEN -180 AND 180),
    arrival_provider              text REFERENCES map_providers(id),
    arrival_provider_place_id     text,
    arrival_timezone              text,
    duration_seconds              integer CHECK (duration_seconds IS NULL OR duration_seconds >= 0),
    created_at                    timestamptz NOT NULL DEFAULT now(),
    updated_at                    timestamptz NOT NULL DEFAULT now(),
    deleted_at                    timestamptz,
    revision                      bigint NOT NULL DEFAULT nextval('global_change_seq')
);
CREATE INDEX nodes_trip_time_idx ON nodes (trip_id, start_date, start_time);
CREATE INDEX nodes_trip_status_idx ON nodes (trip_id, status);

-- 变化（相对 v2）：
--   删 day / end_day（由 start_date 与 trips.start_date 相减派生，见文末视图）
--   删 image_url / image_urls（→ attachments 多图）
--   删 end_time 与 arrival_time 的重复（v2 里 end_time = arrival_time = time 三者互抄）
--   删 unused 'hotel'、所有 *_images、节点级 checklist 字段（v2 无这些）
--   duration text → duration_seconds integer
--   加 place_provider/provider_place_id/coord_system/timezone 为 NULL 语义
--   坐标改为可空（v2 旧数据无坐标的行可保留）


-- ============================================================================
-- 5. 节点之间的连线（edges）
-- ============================================================================

CREATE TABLE edges (
    id                text PRIMARY KEY,
    trip_id           text NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    source_node_id    text NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    target_node_id    text NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    source_anchor     text NOT NULL DEFAULT 'place'
                      CHECK (source_anchor IN ('place','departure','arrival')),
    target_anchor     text NOT NULL DEFAULT 'place'
                      CHECK (target_anchor IN ('place','departure','arrival')),
    link_kind         text NOT NULL DEFAULT 'connection'
                      CHECK (link_kind IN ('connection','transport_leg')),
    transport_type    text NOT NULL DEFAULT 'car' CHECK (transport_type IN
                      ('walk','car','taxi','transit','bus','subway','train',
                       'high_speed_rail','ferry','other')),
    route_preference  text NOT NULL DEFAULT 'recommended' CHECK (route_preference IN
                      ('recommended','fastest','shortest','avoid_tolls','avoid_highways')),
    is_manual         boolean NOT NULL DEFAULT false,
    is_locked         boolean NOT NULL DEFAULT false,
    display_status    text NOT NULL DEFAULT 'visible' CHECK (display_status IN ('visible','hidden')),
    sort_order        bigint NOT NULL DEFAULT 0,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    deleted_at        timestamptz,
    revision          bigint NOT NULL DEFAULT nextval('global_change_seq')
);
CREATE INDEX edges_trip_order_idx ON edges (trip_id, sort_order, id);
-- 同一行程里同一对起终点+同一种连线类型只允许一条（v2 没有唯一约束，允许重复）
CREATE UNIQUE INDEX edges_link_key
    ON edges (trip_id, source_node_id, target_node_id, link_kind) WHERE deleted_at IS NULL;

-- 变化（相对 v2）：
--   source/target → source_node_id/target_node_id（明确语义，并可级联删除）
--   is_manual/is_locked 由 integer 改 boolean
--   duration text / distance text 删除 → 距离与耗时统一由 route_segments 提供
--     （v2 这些是字符串，值来自路线接口，属于缓存而不是事实）


-- ============================================================================
-- 6. 清单（checklist）
-- ============================================================================

CREATE TABLE checklist_items (
    id                     text PRIMARY KEY,
    trip_id                text NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    title                  text NOT NULL,
    category               text NOT NULL DEFAULT 'other' CHECK (category IN
                           ('documents','bookings','personal','shared','other')),
    notes                  text NOT NULL DEFAULT '',
    link_url               text NOT NULL DEFAULT '',
    due_date               date,                          -- v2 是 text；提醒可直接用它
    sort_order             integer NOT NULL DEFAULT 0,
    created_by_member_id   text REFERENCES trip_members(id),
    created_at             timestamptz NOT NULL DEFAULT now(),
    updated_at             timestamptz NOT NULL DEFAULT now(),
    deleted_at             timestamptz,
    revision               bigint NOT NULL DEFAULT nextval('global_change_seq')
);
CREATE INDEX checklist_items_trip_idx ON checklist_items (trip_id, category, sort_order, id);

-- 谁负责/谁已确认。v2 两张表 checklist_members + checklist_item_members
-- 合并语义后：成员 → trip_members，关联 → checklist_assignments。
CREATE TABLE checklist_assignments (
    item_id      text NOT NULL REFERENCES checklist_items(id) ON DELETE CASCADE,
    member_id    text NOT NULL REFERENCES trip_members(id) ON DELETE CASCADE,
    confirmed_at timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    revision     bigint NOT NULL DEFAULT nextval('global_change_seq'),
    PRIMARY KEY (item_id, member_id)
);
CREATE INDEX checklist_assignments_member_idx ON checklist_assignments (member_id);


-- ============================================================================
-- 7. 附件：图片 + PDF（v2 只有 image_urls 字符串）
-- ============================================================================

CREATE TABLE attachments (
    id                    text PRIMARY KEY,
    trip_id               text NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    owner_type            text NOT NULL CHECK (owner_type IN
                          ('trip','node','lodging','stay','checklist_item','expense')),
    owner_id              text NOT NULL,                  -- 多态引用，不建 FK
    kind                  text NOT NULL CHECK (kind IN ('image','pdf','file')),
    storage_key           text NOT NULL,                  -- 物理路径/对象存储 key，如 /data/uploads/<id>.pdf
    original_name         text NOT NULL DEFAULT '',
    mime_type             text NOT NULL DEFAULT '',
    size_bytes            bigint NOT NULL DEFAULT 0 CHECK (size_bytes >= 0),
    width                 integer,
    height                integer,
    page_count            integer,                        -- PDF 页数，方便小程序预览/分页
    caption               text NOT NULL DEFAULT '',
    sort_order            integer NOT NULL DEFAULT 0,
    uploaded_by_member_id text REFERENCES trip_members(id),
    created_at            timestamptz NOT NULL DEFAULT now(),
    updated_at            timestamptz NOT NULL DEFAULT now(),
    deleted_at            timestamptz,
    revision              bigint NOT NULL DEFAULT nextval('global_change_seq')
);
CREATE UNIQUE INDEX attachments_storage_key ON attachments (storage_key);
CREATE INDEX attachments_owner_idx
    ON attachments (trip_id, owner_type, owner_id, sort_order, id);

-- 用法：一张图/一个 PDF = 一条 attachments；节点封面 = nodes.cover_attachment_id；
-- 行程封面 = trips.cover_attachment_id。“PDF 查看”不需要新表，读 attachments + 取文件即可。


-- ============================================================================
-- 8. 费用（v2 完全没有）
-- ============================================================================

CREATE TABLE expenses (
    id                     text PRIMARY KEY,
    trip_id                text NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    category               text NOT NULL DEFAULT 'other' CHECK (category IN
                           ('accommodation','transport','food','ticket','shopping','other')),
    title                  text NOT NULL,
    amount                 numeric(12,2) NOT NULL CHECK (amount >= 0),   -- 原币金额
    currency               char(3) NOT NULL DEFAULT 'CNY',                -- ISO 4217
    exchange_rate          numeric(14,6) NOT NULL DEFAULT 1,              -- → 基准币
    base_amount            numeric(12,2) GENERATED ALWAYS AS
                           (round(amount * exchange_rate, 2)) STORED,      -- 换算后（基准币）
    base_currency          char(3) NOT NULL DEFAULT 'CNY',
    spent_date             date,
    paid_by_member_id      text REFERENCES trip_members(id),
    status                 text NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','actual')),
    notes                  text NOT NULL DEFAULT '',
    stay_id                text REFERENCES stays(id),                     -- 可关联到住宿
    node_id                text REFERENCES nodes(id),                     -- 可关联到活动
    attachment_id          text REFERENCES attachments(id),               -- 发票/收据
    created_by_member_id   text REFERENCES trip_members(id),
    created_at             timestamptz NOT NULL DEFAULT now(),
    updated_at             timestamptz NOT NULL DEFAULT now(),
    deleted_at             timestamptz,
    revision               bigint NOT NULL DEFAULT nextval('global_change_seq')
);
CREATE INDEX expenses_trip_idx ON expenses (trip_id, spent_date, id);

-- 分摊成员（AA）。不建这张表就只能“平摊”，没法记“某人没吃这顿”。
CREATE TABLE expense_shares (
    expense_id   text NOT NULL REFERENCES expenses(id) ON DELETE CASCADE,
    member_id    text NOT NULL REFERENCES trip_members(id) ON DELETE CASCADE,
    share_amount numeric(12,2) NOT NULL DEFAULT 0 CHECK (share_amount >= 0),
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    revision     bigint NOT NULL DEFAULT nextval('global_change_seq'),
    PRIMARY KEY (expense_id, member_id)
);
CREATE INDEX expense_shares_member_idx ON expense_shares (member_id);


-- ============================================================================
-- 9. 出发前提醒（v2 完全没有）
-- ============================================================================

CREATE TABLE reminders (
    id                     text PRIMARY KEY,
    trip_id                text NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    node_id                text REFERENCES nodes(id),
    stay_id                text REFERENCES stays(id),
    title                  text NOT NULL,
    body                   text NOT NULL DEFAULT '',
    remind_at              timestamptz NOT NULL,          -- 绝对时刻；到点任务扫 status='pending'
    created_by_member_id   text REFERENCES trip_members(id),
    status                 text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','done','cancelled')),
    created_at             timestamptz NOT NULL DEFAULT now(),
    updated_at             timestamptz NOT NULL DEFAULT now(),
    deleted_at             timestamptz,
    revision               bigint NOT NULL DEFAULT nextval('global_change_seq')
);
CREATE INDEX reminders_due_idx ON reminders (remind_at) WHERE status = 'pending' AND deleted_at IS NULL;

-- 每个提醒发给谁、走哪个渠道、发没发成功
CREATE TABLE reminder_deliveries (
    id              text PRIMARY KEY,
    reminder_id     text NOT NULL REFERENCES reminders(id) ON DELETE CASCADE,
    member_id       text NOT NULL REFERENCES trip_members(id) ON DELETE CASCADE,
    -- wechat_miniprogram=小程序订阅消息, wechat_official=公众号模板消息
    channel         text NOT NULL CHECK (channel IN
                    ('wechat_miniprogram','wechat_official','email','sms','push')),
    scheduled_at    timestamptz NOT NULL,
    sent_at         timestamptz,
    status          text NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','sent','failed','skipped')),
    attempt_count   integer NOT NULL DEFAULT 0,
    error_message   text NOT NULL DEFAULT '',
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    revision        bigint NOT NULL DEFAULT nextval('global_change_seq'),
    UNIQUE (reminder_id, member_id, channel)
);
CREATE INDEX reminder_deliveries_due_idx
    ON reminder_deliveries (scheduled_at) WHERE status = 'pending';


-- ============================================================================
-- 9.5 手机号/邮箱验证码（登录、绑定、重置密码用；临时数据，不进同步）
-- ============================================================================

CREATE TABLE verification_codes (
    id             text PRIMARY KEY,
    channel        text NOT NULL CHECK (channel IN ('sms','email')),
    target         text NOT NULL,                  -- 手机号 / 邮箱
    purpose        text NOT NULL CHECK (purpose IN ('login','bind','reset')),
    code_hash      text NOT NULL,                  -- 只存哈希，不存明文
    expires_at     timestamptz NOT NULL,
    used_at        timestamptz,
    attempt_count  integer NOT NULL DEFAULT 0,
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX verification_codes_target_idx
    ON verification_codes (target, purpose, created_at DESC);


-- ============================================================================
-- 10. 缓存表（不参与同步、不走 revision；可随时清空重建）
-- ============================================================================

CREATE TABLE route_segments (
    id                   text PRIMARY KEY,
    trip_id              text NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    link_type            text NOT NULL CHECK (link_type IN
                         ('edge','transport_node','lodging_connection')),
    link_id              text NOT NULL,
    provider             text NOT NULL REFERENCES map_providers(id),
    travel_mode          text NOT NULL,
    origin_lat           double precision NOT NULL,
    origin_lng           double precision NOT NULL,
    destination_lat      double precision NOT NULL,
    destination_lng      double precision NOT NULL,
    request_fingerprint  text NOT NULL,
    geometry             jsonb NOT NULL DEFAULT '[]'::jsonb,   -- [[lng,lat],...] 折线点
    coord_system         text NOT NULL DEFAULT 'wgs84'
                         CHECK (coord_system IN ('wgs84','gcj02','bd09')),
    distance_meters      integer,
    duration_seconds     integer,
    distance_text        text NOT NULL DEFAULT '',
    duration_text        text NOT NULL DEFAULT '',
    status               text NOT NULL DEFAULT 'fresh'
                         CHECK (status IN ('fresh','stale','error')),
    expires_at           timestamptz,
    error_message        text NOT NULL DEFAULT '',
    requested_at         timestamptz,
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX route_segments_link_key ON route_segments (trip_id, link_type, link_id);

CREATE TABLE geocode_cache (
    cache_key    text PRIMARY KEY,
    payload      jsonb NOT NULL,
    expires_at   timestamptz NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX geocode_cache_expires_idx ON geocode_cache (expires_at);


-- ============================================================================
-- 11. 循环外键补齐：封面附件 → attachments
-- ============================================================================

ALTER TABLE trips
    ADD CONSTRAINT trips_cover_attachment_fkey
    FOREIGN KEY (cover_attachment_id) REFERENCES attachments(id);

ALTER TABLE nodes
    ADD CONSTRAINT nodes_cover_attachment_fkey
    FOREIGN KEY (cover_attachment_id) REFERENCES attachments(id);

ALTER TABLE lodgings
    ADD CONSTRAINT lodgings_cover_attachment_fkey
    FOREIGN KEY (cover_attachment_id) REFERENCES attachments(id);


-- ============================================================================
-- 12. 为所有带 revision 的表挂触发器
-- ============================================================================

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'users','user_identities','trips','trip_members','trip_access_links',
        'lodgings','stays','nodes','edges',
        'checklist_items','checklist_assignments',
        'attachments','expenses','expense_shares',
        'reminders','reminder_deliveries'
    ] LOOP
        EXECUTE format(
            'CREATE TRIGGER trg_%I_revision BEFORE INSERT OR UPDATE ON %I '
            'FOR EACH ROW EXECUTE FUNCTION bump_revision()',
            t, t
        );
    END LOOP;
END $$;


-- ============================================================================
-- 13. 兼容旧接口用的派生视图
-- ============================================================================

-- v2 的 node.day 不再落库；需要时从行程第一天算
CREATE OR REPLACE VIEW nodes_with_day AS
SELECT n.*,
       CASE WHEN n.start_date IS NOT NULL AND t.start_date IS NOT NULL
            THEN (n.start_date - t.start_date) + 1
       END AS day
FROM nodes n
JOIN trips t ON t.id = n.trip_id;

-- 住宿在时间线上的“入住/退房”行（可选，替代原先被删掉的 nodes.type='hotel'）
CREATE OR REPLACE VIEW stays_with_day AS
SELECT s.*,
       (s.check_in_date - t.start_date) + 1  AS check_in_day,
       (s.check_out_date - t.start_date) + 1 AS check_out_day
FROM stays s
JOIN trips t ON t.id = s.trip_id;

-- 多人协作后续可加：expense_balances（按成员汇总）视图
-- CREATE VIEW trip_expense_summary AS
-- SELECT trip_id, member_id, SUM(...) ...;


-- ============================================================================
-- 附：迁移清单（v2 → v3）
--
--  1) 先备份：pg_dump -Fc voyageplanner > backup-$(date +%F).dump
--  2) 建新表（本文件 0–11 节）；保留旧表名直到数据搬完
--  3) 建默认用户并把旧行程归给它：
--       INSERT INTO users(id, nickname) VALUES ('user_legacy','旅行者');
--       INSERT INTO trip_members(id, trip_id, user_id, name, role) SELECT ...
--     （每个行程一条 owner 成员；checklist_members 按名字去重并入 trip_members）
--  4) trips.slug 保留；给每条行程生成 trips.id（ULID，或直接用 slug）
--  5) 子表 trip_slug → trip_id：加列、回填、改名删除旧列
--  6) 节点时间：text → date/time；删 day / end_day / 冗余 arrival_time；
--       'hotel' 节点→映射为 lodgings+stays 或降级为 activity（需人工核对 10 行）
--  7) 图片：image_url / image_urls → attachments 行（storage_key 保留原文件名）
--     trips.car_image_url → attachments（owner_type='trip'）
--  8) stays：check_in_day/check_out_day 删除；price → expenses；日期改 date/time
--  9) 最后挂触发器 + 唯一约束（大表可先 NOT VALID 再 VALIDATE）
-- 10) 更新 schema_migrations（version=3）；应用层把所有 ? / :name 参数适配照旧
--
-- 需要改的应用代码（与迁移同步）：
--  * 所有数据库写入补 revision/updated_at（触发器已自动处理，可不管）
--  * serialize_trip 输出 day 改为视图或计算；type='hotel' 分支删除
--  * 节点/边的 snake_case 契约统一（建议全套改 camelCase 或全套 snake_case）
--  * 新增 auth 中间件（users / trip_members 鉴权）
-- ============================================================================
