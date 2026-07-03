"""
Bot middleware: runs after every handled update.

Fix #7: last_active only written if stored value is > 5 minutes stale,
cutting DB writes substantially with no meaningful loss for inactive_7d/30d queries.

PTB v21 note: Application.post_update is not assignable. We use a low-priority
handler (group=-1) that runs on ALL updates to update last_active.
"""

import logging
from datetime import datetime, timedelta

from telegram import Update
from telegram.ext import ContextTypes, MessageHandler, TypeHandler, filters

logger = logging.getLogger(__name__)

_LAST_ACTIVE_UPDATE_INTERVAL = timedelta(minutes=5)


async def _update_last_active(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Update user's last_active timestamp if > 5 minutes stale."""
    if not update.effective_user:
        return

    user_id = update.effective_user.id
    username = update.effective_user.username

    try:
        from bot.db.queries import get_or_create_user, update_last_active

        user = await get_or_create_user(user_id, username)
        now = datetime.utcnow()

        # Fix #7: Only write if > 5min stale
        last_active_str = user.get("last_active")
        if last_active_str:
            try:
                last_active = datetime.fromisoformat(last_active_str)
                if (now - last_active) < _LAST_ACTIVE_UPDATE_INTERVAL:
                    return  # Recent enough, skip the write
            except ValueError:
                pass  # Bad timestamp — update it

        await update_last_active(user_id, now)

    except Exception as e:
        # Never crash the bot over a middleware failure
        logger.debug(f"last_active middleware error for user {user_id}: {e}")


def update_last_active_handler():
    """
    Return a TypeHandler that runs on every Update to keep last_active fresh.
    Registered at group=-1 so it runs alongside (not instead of) regular handlers.
    """
    return TypeHandler(Update, _update_last_active)
