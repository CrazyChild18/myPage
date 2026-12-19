-- ============================================================================
-- VoyagePlanner · Schema v5（2026-12-19）
-- A5 账号密码登录：用户名大小写不敏感唯一。
-- ============================================================================

CREATE UNIQUE INDEX IF NOT EXISTS users_username_lower_key
    ON users (lower(username)) WHERE username IS NOT NULL AND deleted_at IS NULL;
