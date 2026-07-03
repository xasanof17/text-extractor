-- Migration 005: Scheduled notifications and broadcast support

CREATE TABLE IF NOT EXISTS scheduled_notifications (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    target_segment      TEXT NOT NULL,    -- all|free_only|premium_only|inactive_7d|inactive_30d
    message             TEXT NOT NULL,
    image_file_id       TEXT,             -- Telegram file_id for photo (optional)
    button_text         TEXT,             -- Inline button label (optional)
    button_url          TEXT,             -- Inline button URL (optional)
    notification_type   TEXT NOT NULL DEFAULT 'text',  -- text|text+image|text+button
    is_service_message  INTEGER NOT NULL DEFAULT 0,    -- 1 = bypasses promo_opt_out
    scheduled_for       TEXT NOT NULL,    -- ISO datetime string
    sent_at             TEXT,             -- Stamped BEFORE send loop (Fix #5)
    created_by          INTEGER NOT NULL, -- admin telegram_id
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_scheduled_notifs_fire ON scheduled_notifications(scheduled_for, sent_at);
