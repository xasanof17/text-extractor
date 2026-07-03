-- Migration 002: Add history expiry support
-- Adds index for efficient time-based purge queries.

CREATE INDEX IF NOT EXISTS idx_history_user_timestamp ON history(user_id, timestamp);
