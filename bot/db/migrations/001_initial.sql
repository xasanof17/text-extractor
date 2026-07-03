-- Migration 001: Initial schema
-- Creates all core tables with all columns needed for the full feature set.
-- Future migrations add/modify columns rather than recreating tables.

-- ── Users ─────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS users (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id         INTEGER NOT NULL UNIQUE,
    username            TEXT,
    language            TEXT DEFAULT 'auto',       -- user-set language preference
    premium_type        TEXT NOT NULL DEFAULT 'free',  -- free|trial|paid|lifetime|credits
    premium_expiry      TEXT,                      -- ISO datetime string, NULL = no expiry
    credits_remaining   INTEGER NOT NULL DEFAULT 0,
    daily_count         INTEGER NOT NULL DEFAULT 0,
    last_reset          TEXT,                      -- date string YYYY-MM-DD
    last_active         TEXT,                      -- ISO datetime string
    promo_opt_out       INTEGER NOT NULL DEFAULT 0, -- 0=subscribed, 1=opted out
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ── Extraction History ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS history (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id             INTEGER NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
    file_hash           TEXT NOT NULL,             -- SHA-256 hex digest
    file_name           TEXT,
    file_type           TEXT,                      -- MIME type
    extracted_text      TEXT,
    extracted_links     TEXT,                      -- JSON array
    extracted_tables    TEXT,                      -- JSON array of {markdown, json}
    confidence          REAL,
    engine_used         TEXT,
    page_count          INTEGER DEFAULT 1,
    language            TEXT,
    timestamp           TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_history_user_id ON history(user_id);
CREATE INDEX IF NOT EXISTS idx_history_file_hash ON history(user_id, file_hash);
CREATE INDEX IF NOT EXISTS idx_history_timestamp ON history(timestamp);

-- ── Premium Codes ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS premium_codes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code_hash   TEXT NOT NULL UNIQUE,              -- SHA-256 of the plaintext code
    created_by  INTEGER NOT NULL,                  -- admin telegram_id
    used_by     INTEGER,                           -- telegram_id of redeemer
    used_at     TEXT,                              -- ISO datetime string
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ── Activity Log ──────────────────────────────────────────────────────────────
-- Logs every significant event across the bot.
-- action_type values: file_processed, premium_granted, credits_added, code_redeemed,
--                     limit_hit, admin_action, error, new_user, promo_opted_out,
--                     security_rejection, cache_hit, premium_expired
CREATE TABLE IF NOT EXISTS activity_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER,                           -- NULL for system events
    action_type TEXT NOT NULL,
    detail      TEXT,                              -- JSON or free text
    tier        TEXT,                              -- which tier allowed/blocked the request
    timestamp   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_activity_log_user_id ON activity_log(user_id);
CREATE INDEX IF NOT EXISTS idx_activity_log_type ON activity_log(action_type);
CREATE INDEX IF NOT EXISTS idx_activity_log_timestamp ON activity_log(timestamp);

-- ── Admin Notification Subscriptions ─────────────────────────────────────────
-- Opt-in live DM feed. Default: no admin subscribed to anything.
CREATE TABLE IF NOT EXISTS admin_subscriptions (
    admin_id    INTEGER NOT NULL,
    action_type TEXT NOT NULL,
    PRIMARY KEY (admin_id, action_type)
);

-- ── Admin Log (admin-action audit trail, never auto-purged) ──────────────────
CREATE TABLE IF NOT EXISTS admin_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id    INTEGER NOT NULL,
    action      TEXT NOT NULL,
    target_user_id INTEGER,
    detail      TEXT,
    timestamp   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ── Burst Tracking ────────────────────────────────────────────────────────────
-- Stores timestamps of recent file submissions per user for sliding-window burst check.
CREATE TABLE IF NOT EXISTS burst_tracking (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    timestamp   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_burst_user_time ON burst_tracking(user_id, timestamp);

-- ── Schema Versions ───────────────────────────────────────────────────────────
-- Tracked by the migration runner. Do not edit manually.
CREATE TABLE IF NOT EXISTS schema_versions (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
