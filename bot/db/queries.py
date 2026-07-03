"""
All database queries for Telegram Text Extractor Bot.

⚠️ MAIN PROCESS ONLY — Every function here must be called from the main event loop
process. Never import or call this module from ProcessPoolExecutor workers.
aiosqlite connections are NOT picklable and will not cross process boundaries.
"""

import json
import logging
from datetime import datetime, timedelta, date
from typing import Any, Dict, List, Optional, Tuple

from bot.db.database import get_db

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# User operations
# ─────────────────────────────────────────────────────────────────────────────

async def get_or_create_user(telegram_id: int, username: Optional[str] = None) -> Dict[str, Any]:
    """Get existing user or create a new one. Returns user row as dict."""
    db = get_db()
    async with db.execute(
        "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
    ) as cursor:
        row = await cursor.fetchone()

    if row is None:
        await db.execute(
            """INSERT INTO users (telegram_id, username, last_active, last_reset)
               VALUES (?, ?, datetime('now'), date('now'))""",
            (telegram_id, username),
        )
        await db.commit()
        await log_activity(telegram_id, "new_user", f"username={username}")

        async with db.execute(
            "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
        ) as cursor:
            row = await cursor.fetchone()

    return dict(row)


async def update_language(telegram_id: int, language: str) -> None:
    """Update a user's preferred language."""
    db = get_db()
    await db.execute(
        "UPDATE users SET language = ? WHERE telegram_id = ?",
        (language, telegram_id),
    )
    await db.commit()


async def reset_daily_counts_if_needed(telegram_id: int) -> None:
    """Reset daily_count to 0 if it's a new day since last_reset."""
    db = get_db()
    today = date.today().isoformat()

    async with db.execute(
        "SELECT last_reset FROM users WHERE telegram_id = ?", (telegram_id,)
    ) as cursor:
        row = await cursor.fetchone()

    if row and row["last_reset"] != today:
        await db.execute(
            "UPDATE users SET daily_count = 0, last_reset = ? WHERE telegram_id = ?",
            (today, telegram_id),
        )
        await db.commit()


async def increment_daily_count(telegram_id: int) -> None:
    """Increment the user's daily file count."""
    db = get_db()
    await db.execute(
        "UPDATE users SET daily_count = daily_count + 1 WHERE telegram_id = ?",
        (telegram_id,),
    )
    await db.commit()


async def update_last_active(telegram_id: int, now: datetime) -> None:
    """Update the user's last_active timestamp."""
    db = get_db()
    await db.execute(
        "UPDATE users SET last_active = ? WHERE telegram_id = ?",
        (now.isoformat(), telegram_id),
    )
    await db.commit()


async def set_promo_opt_out(telegram_id: int, opted_out: bool) -> None:
    """Set the user's promotional message opt-out status."""
    db = get_db()
    await db.execute(
        "UPDATE users SET promo_opt_out = ? WHERE telegram_id = ?",
        (1 if opted_out else 0, telegram_id),
    )
    await db.commit()


async def get_all_users() -> List[Dict[str, Any]]:
    """Get all users (for admin stats and broadcasts)."""
    db = get_db()
    async with db.execute("SELECT * FROM users ORDER BY created_at DESC") as cursor:
        rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_users_by_segment(segment: str) -> List[Dict[str, Any]]:
    """
    Get users filtered by broadcast segment.
    
    segment: all | free_only | premium_only | inactive_7d | inactive_30d
    """
    db = get_db()
    now = datetime.utcnow().isoformat()
    
    if segment == "all":
        query = "SELECT * FROM users"
        params: tuple = ()
    elif segment == "free_only":
        query = "SELECT * FROM users WHERE premium_type = 'free'"
        params = ()
    elif segment == "premium_only":
        query = "SELECT * FROM users WHERE premium_type IN ('paid', 'lifetime', 'credits', 'trial')"
        params = ()
    elif segment == "inactive_7d":
        cutoff = (datetime.utcnow() - timedelta(days=7)).isoformat()
        query = "SELECT * FROM users WHERE last_active < ? OR last_active IS NULL"
        params = (cutoff,)
    elif segment == "inactive_30d":
        cutoff = (datetime.utcnow() - timedelta(days=30)).isoformat()
        query = "SELECT * FROM users WHERE last_active < ? OR last_active IS NULL"
        params = (cutoff,)
    else:
        raise ValueError(f"Unknown segment: {segment!r}")

    async with db.execute(query, params) as cursor:
        rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def count_users_by_type() -> Dict[str, int]:
    """Count users grouped by premium_type (for admin dashboard)."""
    db = get_db()
    async with db.execute(
        "SELECT premium_type, COUNT(*) as cnt FROM users GROUP BY premium_type"
    ) as cursor:
        rows = await cursor.fetchall()
    return {row["premium_type"]: row["cnt"] for row in rows}


# ─────────────────────────────────────────────────────────────────────────────
# History operations
# ─────────────────────────────────────────────────────────────────────────────

async def save_history(
    user_id: int,
    file_hash: str,
    file_name: Optional[str],
    file_type: Optional[str],
    extracted_text: str,
    extracted_links: List[str],
    extracted_tables: List[Dict],
    confidence: float,
    engine_used: Optional[str],
    page_count: int,
    language: Optional[str],
) -> int:
    """Save an extraction result to history. Returns the new row ID."""
    db = get_db()
    cursor = await db.execute(
        """INSERT INTO history
           (user_id, file_hash, file_name, file_type, extracted_text,
            extracted_links, extracted_tables, confidence, engine_used, page_count, language)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            user_id, file_hash, file_name, file_type, extracted_text,
            json.dumps(extracted_links), json.dumps(extracted_tables),
            confidence, engine_used, page_count, language,
        ),
    )
    await db.commit()
    return cursor.lastrowid


async def get_history_by_hash(user_id: int, file_hash: str) -> Optional[Dict[str, Any]]:
    """
    Look up a previous extraction by file hash for this user.
    Returns None if not found (cache miss).
    """
    db = get_db()
    async with db.execute(
        """SELECT * FROM history
           WHERE user_id = ? AND file_hash = ?
           ORDER BY timestamp DESC LIMIT 1""",
        (user_id, file_hash),
    ) as cursor:
        row = await cursor.fetchone()

    if row is None:
        return None

    result = dict(row)
    # Parse JSON fields back to Python objects
    result["extracted_links"] = json.loads(result["extracted_links"] or "[]")
    result["extracted_tables"] = json.loads(result["extracted_tables"] or "[]")
    return result


async def get_user_history(user_id: int, limit: int = 10, offset: int = 0) -> List[Dict[str, Any]]:
    """Get a user's extraction history, newest first."""
    db = get_db()
    async with db.execute(
        "SELECT * FROM history WHERE user_id = ? ORDER BY timestamp DESC LIMIT ? OFFSET ?",
        (user_id, limit, offset),
    ) as cursor:
        rows = await cursor.fetchall()

    results = []
    for row in rows:
        r = dict(row)
        r["extracted_links"] = json.loads(r["extracted_links"] or "[]")
        r["extracted_tables"] = json.loads(r["extracted_tables"] or "[]")
        results.append(r)
    return results


async def delete_user_history(user_id: int) -> int:
    """Delete all history for a user. Returns number of deleted rows."""
    db = get_db()
    cursor = await db.execute("DELETE FROM history WHERE user_id = ?", (user_id,))
    await db.commit()
    return cursor.rowcount


async def purge_old_history(expiry_days: int) -> int:
    """Delete history entries older than expiry_days. Returns deleted count."""
    db = get_db()
    cursor = await db.execute(
        "DELETE FROM history WHERE timestamp < datetime('now', ? || ' days')",
        (f"-{expiry_days}",),
    )
    await db.commit()
    return cursor.rowcount


# ─────────────────────────────────────────────────────────────────────────────
# Burst tracking
# ─────────────────────────────────────────────────────────────────────────────

async def record_burst_event(user_id: int) -> None:
    """Record a file submission timestamp for burst rate limiting."""
    db = get_db()
    await db.execute(
        "INSERT INTO burst_tracking (user_id) VALUES (?)", (user_id,)
    )
    await db.commit()


async def count_recent_burst(user_id: int, window_seconds: int) -> int:
    """Count file submissions within the last window_seconds for a user."""
    db = get_db()
    async with db.execute(
        """SELECT COUNT(*) FROM burst_tracking
           WHERE user_id = ?
           AND timestamp > datetime('now', ? || ' seconds')""",
        (user_id, f"-{window_seconds}"),
    ) as cursor:
        row = await cursor.fetchone()
    return row[0] if row else 0


async def cleanup_old_burst_events(window_seconds: int = 120) -> None:
    """Remove burst tracking entries older than 2x the window (cleanup)."""
    db = get_db()
    await db.execute(
        "DELETE FROM burst_tracking WHERE timestamp < datetime('now', ? || ' seconds')",
        (f"-{window_seconds}",),
    )
    await db.commit()


# ─────────────────────────────────────────────────────────────────────────────
# Premium codes
# ─────────────────────────────────────────────────────────────────────────────

async def save_premium_code(code_hash: str, created_by: int) -> None:
    """Store a hashed premium access code."""
    db = get_db()
    await db.execute(
        "INSERT INTO premium_codes (code_hash, created_by) VALUES (?, ?)",
        (code_hash, created_by),
    )
    await db.commit()


async def redeem_premium_code(code_hash: str, user_id: int) -> bool:
    """
    Attempt to redeem a premium code by its hash.
    Returns True if successful, False if code not found or already used.
    """
    db = get_db()
    async with db.execute(
        "SELECT id, used_by FROM premium_codes WHERE code_hash = ?", (code_hash,)
    ) as cursor:
        row = await cursor.fetchone()

    if row is None or row["used_by"] is not None:
        return False

    # Mark as used
    await db.execute(
        "UPDATE premium_codes SET used_by = ?, used_at = datetime('now') WHERE code_hash = ?",
        (user_id, code_hash),
    )
    # Grant paid premium (30 days)
    await db.execute(
        """UPDATE users SET premium_type = 'paid',
           premium_expiry = datetime('now', '+30 days')
           WHERE telegram_id = ?""",
        (user_id,),
    )
    await db.commit()
    return True


# ─────────────────────────────────────────────────────────────────────────────
# Credits (atomic — Fix #1)
# ─────────────────────────────────────────────────────────────────────────────

async def atomic_decrement_credits(telegram_id: int) -> bool:
    """
    Atomically check and decrement credits_remaining in a single SQL statement.
    
    Fix #1: Prevents race condition where two concurrent jobs both pass the
    credits > 0 check before either decrements, resulting in negative credits.
    
    Returns:
        True if credits were successfully decremented (job may proceed)
        False if credits were 0 (job should be rejected)
    """
    db = get_db()
    cursor = await db.execute(
        """UPDATE users
           SET credits_remaining = credits_remaining - 1
           WHERE telegram_id = ? AND credits_remaining > 0""",
        (telegram_id,),
    )
    await db.commit()
    return cursor.rowcount > 0  # 0 rows = insufficient credits


async def refund_credit(telegram_id: int) -> None:
    """
    Refund one credit to a user after a job failure, timeout, or error.
    Called in the except/finally block of file_handler.py.
    """
    db = get_db()
    await db.execute(
        "UPDATE users SET credits_remaining = credits_remaining + 1 WHERE telegram_id = ?",
        (telegram_id,),
    )
    await db.commit()
    logger.debug(f"Credit refunded to user {telegram_id}")


async def add_credits(telegram_id: int, amount: int) -> None:
    """Add credits to a user's balance (additive, not set)."""
    db = get_db()
    await db.execute(
        "UPDATE users SET credits_remaining = credits_remaining + ?, premium_type = 'credits' WHERE telegram_id = ?",
        (amount, telegram_id),
    )
    await db.commit()


# ─────────────────────────────────────────────────────────────────────────────
# Premium management
# ─────────────────────────────────────────────────────────────────────────────

async def grant_premium(telegram_id: int, days: int = 30) -> None:
    """Grant paid premium for N days."""
    db = get_db()
    await db.execute(
        """UPDATE users SET premium_type = 'paid',
           premium_expiry = datetime('now', ? || ' days')
           WHERE telegram_id = ?""",
        (f"+{days}", telegram_id),
    )
    await db.commit()


async def grant_lifetime(telegram_id: int) -> None:
    """Grant lifetime premium (no expiry)."""
    db = get_db()
    await db.execute(
        "UPDATE users SET premium_type = 'lifetime', premium_expiry = NULL WHERE telegram_id = ?",
        (telegram_id,),
    )
    await db.commit()


async def revoke_premium(telegram_id: int) -> None:
    """Revoke premium and revert user to free tier."""
    db = get_db()
    await db.execute(
        "UPDATE users SET premium_type = 'free', premium_expiry = NULL, credits_remaining = 0 WHERE telegram_id = ?",
        (telegram_id,),
    )
    await db.commit()


async def auto_revert_expired_premium(telegram_id: int) -> bool:
    """
    Check if a paid user's premium has expired and auto-revert to free.
    Returns True if premium was reverted, False if still active.
    """
    db = get_db()
    async with db.execute(
        """SELECT premium_type, premium_expiry FROM users WHERE telegram_id = ?""",
        (telegram_id,),
    ) as cursor:
        row = await cursor.fetchone()

    if row and row["premium_type"] == "paid" and row["premium_expiry"]:
        expiry = datetime.fromisoformat(row["premium_expiry"])
        if datetime.utcnow() > expiry:
            await db.execute(
                "UPDATE users SET premium_type = 'free', premium_expiry = NULL WHERE telegram_id = ?",
                (telegram_id,),
            )
            await db.commit()
            await log_activity(telegram_id, "premium_expired", "auto-reverted to free")
            return True
    return False


# ─────────────────────────────────────────────────────────────────────────────
# Activity log
# ─────────────────────────────────────────────────────────────────────────────

async def log_activity(
    user_id: Optional[int],
    action_type: str,
    detail: Optional[str] = None,
    tier: Optional[str] = None,
) -> None:
    """
    Log a significant event to the activity_log table.
    
    ⚠️ MAIN PROCESS ONLY — Never call from worker processes.
    
    action_type options:
        file_processed, premium_granted, credits_added, code_redeemed,
        limit_hit, admin_action, error, new_user, promo_opted_out,
        security_rejection, cache_hit, premium_expired
    """
    db = get_db()
    await db.execute(
        "INSERT INTO activity_log (user_id, action_type, detail, tier) VALUES (?, ?, ?, ?)",
        (user_id, action_type, detail, tier),
    )
    await db.commit()


async def get_activity_log(
    action_type: Optional[str] = None,
    user_id: Optional[int] = None,
    days: Optional[int] = None,
    limit: int = 10,
    offset: int = 0,
) -> Tuple[List[Dict[str, Any]], int]:
    """
    Query activity log with optional filters.
    Returns (rows, total_count) for pagination.
    """
    db = get_db()
    conditions = []
    params: list = []

    if action_type:
        conditions.append("action_type = ?")
        params.append(action_type)
    if user_id:
        conditions.append("user_id = ?")
        params.append(user_id)
    if days:
        conditions.append(f"timestamp > datetime('now', '-{days} days')")

    where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    # Get total count
    async with db.execute(
        f"SELECT COUNT(*) FROM activity_log {where_clause}", params
    ) as cursor:
        total = (await cursor.fetchone())[0]

    # Get page
    async with db.execute(
        f"SELECT * FROM activity_log {where_clause} ORDER BY timestamp DESC LIMIT ? OFFSET ?",
        params + [limit, offset],
    ) as cursor:
        rows = await cursor.fetchall()

    return [dict(r) for r in rows], total


async def purge_old_activity_log(expiry_days: int) -> int:
    """
    Delete activity_log entries older than expiry_days.
    Admin_log entries (admin_action type) are exempt from auto-purge.
    Fix #6: Called by the same cleanup task that purges old history.
    """
    db = get_db()
    cursor = await db.execute(
        """DELETE FROM activity_log
           WHERE action_type != 'admin_action'
           AND timestamp < datetime('now', ? || ' days')""",
        (f"-{expiry_days}",),
    )
    await db.commit()
    return cursor.rowcount


# ─────────────────────────────────────────────────────────────────────────────
# Admin subscriptions
# ─────────────────────────────────────────────────────────────────────────────

async def subscribe_admin(admin_id: int, action_type: str) -> None:
    """Subscribe an admin to live DM notifications for an action_type."""
    db = get_db()
    await db.execute(
        "INSERT OR IGNORE INTO admin_subscriptions (admin_id, action_type) VALUES (?, ?)",
        (admin_id, action_type),
    )
    await db.commit()


async def unsubscribe_admin(admin_id: int, action_type: str) -> None:
    """Unsubscribe an admin from live DM notifications for an action_type."""
    db = get_db()
    await db.execute(
        "DELETE FROM admin_subscriptions WHERE admin_id = ? AND action_type = ?",
        (admin_id, action_type),
    )
    await db.commit()


async def get_subscribers_for_event(action_type: str) -> List[int]:
    """Get list of admin IDs subscribed to a given action_type."""
    db = get_db()
    async with db.execute(
        "SELECT admin_id FROM admin_subscriptions WHERE action_type = ?",
        (action_type,),
    ) as cursor:
        rows = await cursor.fetchall()
    return [row["admin_id"] for row in rows]


# ─────────────────────────────────────────────────────────────────────────────
# Scheduled notifications
# ─────────────────────────────────────────────────────────────────────────────

async def create_scheduled_notification(
    target_segment: str,
    message: str,
    scheduled_for: str,
    created_by: int,
    image_file_id: Optional[str] = None,
    button_text: Optional[str] = None,
    button_url: Optional[str] = None,
    notification_type: str = "text",
    is_service_message: bool = False,
) -> int:
    """Create a scheduled notification. Returns the new row ID."""
    db = get_db()
    cursor = await db.execute(
        """INSERT INTO scheduled_notifications
           (target_segment, message, image_file_id, button_text, button_url,
            notification_type, is_service_message, scheduled_for, created_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            target_segment, message, image_file_id, button_text, button_url,
            notification_type, 1 if is_service_message else 0, scheduled_for, created_by,
        ),
    )
    await db.commit()
    return cursor.lastrowid


async def get_due_notifications() -> List[Dict[str, Any]]:
    """Get scheduled notifications that are due to be sent and haven't been sent yet."""
    db = get_db()
    async with db.execute(
        """SELECT * FROM scheduled_notifications
           WHERE scheduled_for <= datetime('now')
           AND sent_at IS NULL
           ORDER BY scheduled_for ASC""",
    ) as cursor:
        rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def mark_notification_sent(notification_id: int) -> None:
    """
    Mark a scheduled notification as sent.
    Fix #5: This is stamped BEFORE the send loop, not after.
    """
    db = get_db()
    await db.execute(
        "UPDATE scheduled_notifications SET sent_at = datetime('now') WHERE id = ?",
        (notification_id,),
    )
    await db.commit()


# ─────────────────────────────────────────────────────────────────────────────
# Admin log
# ─────────────────────────────────────────────────────────────────────────────

async def log_admin_action(
    admin_id: int,
    action: str,
    target_user_id: Optional[int] = None,
    detail: Optional[str] = None,
) -> None:
    """Log an admin action to the admin_log table (never auto-purged)."""
    db = get_db()
    await db.execute(
        "INSERT INTO admin_log (admin_id, action, target_user_id, detail) VALUES (?, ?, ?, ?)",
        (admin_id, action, target_user_id, detail),
    )
    await db.commit()


# ─────────────────────────────────────────────────────────────────────────────
# Stats
# ─────────────────────────────────────────────────────────────────────────────

async def get_stats() -> Dict[str, Any]:
    """Get aggregate stats for the admin dashboard."""
    db = get_db()

    async with db.execute("SELECT COUNT(*) FROM users") as c:
        total_users = (await c.fetchone())[0]

    async with db.execute(
        "SELECT COUNT(*) FROM history WHERE timestamp > datetime('now', '-1 day')"
    ) as c:
        extractions_today = (await c.fetchone())[0]

    async with db.execute(
        "SELECT COUNT(*) FROM history WHERE timestamp > datetime('now', '-7 days')"
    ) as c:
        extractions_week = (await c.fetchone())[0]

    async with db.execute(
        "SELECT COUNT(*) FROM users WHERE premium_type != 'free'"
    ) as c:
        premium_count = (await c.fetchone())[0]

    async with db.execute(
        "SELECT COUNT(*) FROM activity_log WHERE action_type = 'error' AND timestamp > datetime('now', '-1 day')"
    ) as c:
        errors_today = (await c.fetchone())[0]

    return {
        "total_users": total_users,
        "extractions_today": extractions_today,
        "extractions_week": extractions_week,
        "premium_count": premium_count,
        "errors_today": errors_today,
    }
