"""
Scheduled broadcast background task.

Fix #5: Stamps sent_at BEFORE the send loop, preventing double-send on
process restart after a partial send.
"""

import asyncio
import logging

logger = logging.getLogger(__name__)


async def scheduled_broadcast_task(app) -> None:
    """
    Background task: polls every 60s for due scheduled_notifications.
    Fix #5: sent_at is stamped BEFORE the send loop (idempotent on restart).
    """
    config = app.bot_data.get("config")

    logger.info("Scheduled broadcast task started (60s interval)")

    while True:
        try:
            await asyncio.sleep(60)
            await _fire_due_notifications(app)
        except asyncio.CancelledError:
            logger.info("Scheduled broadcast task cancelled")
            break
        except Exception as e:
            logger.error(f"Scheduled broadcast error: {e}", exc_info=True)


async def _fire_due_notifications(app) -> None:
    """Find and send all due notifications."""
    from bot.db.queries import (
        get_due_notifications,
        mark_notification_sent,
        get_users_by_segment,
    )

    due = await get_due_notifications()
    if not due:
        return

    for notif in due:
        logger.info(f"Firing scheduled notification #{notif['id']} (segment={notif['target_segment']})")

        # Fix #5: STAMP BEFORE SEND LOOP — idempotent on restart
        await mark_notification_sent(notif["id"])

        try:
            users = await get_users_by_segment(notif["target_segment"])
            is_service = bool(notif.get("is_service_message"))

            sent = 0
            for user in users:
                # Exclude promo opt-outs unless it's a service message
                if user.get("promo_opt_out") and not is_service:
                    continue

                try:
                    await _send_single_notification(app.bot, user["telegram_id"], notif)
                    sent += 1
                except Exception as e:
                    logger.debug(f"Failed to send to {user['telegram_id']}: {e}")

                await asyncio.sleep(0.05)  # Rate limit: max 20 msgs/sec

            logger.info(f"Notification #{notif['id']}: sent to {sent} users")

        except Exception as e:
            logger.error(f"Notification #{notif['id']} send loop failed: {e}", exc_info=True)


async def _send_single_notification(bot, telegram_id: int, notif: dict) -> None:
    """Send a single notification to one user (text, text+image, or text+button)."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    message = notif.get("message", "")
    image_file_id = notif.get("image_file_id")
    button_text = notif.get("button_text")
    button_url = notif.get("button_url")
    ntype = notif.get("notification_type", "text")

    # Build inline keyboard if button provided
    keyboard = None
    if button_text and button_url:
        keyboard = InlineKeyboardMarkup(
            [[InlineKeyboardButton(button_text, url=button_url)]]
        )

    if ntype == "text+image" and image_file_id:
        await bot.send_photo(
            telegram_id,
            photo=image_file_id,
            caption=message,
            reply_markup=keyboard,
        )
    else:
        await bot.send_message(
            telegram_id,
            message,
            reply_markup=keyboard,
        )
