"""
Admin panel command handlers.

All commands guard: if user_id not in config.ADMIN_IDS → log attempt + return.
"""

import asyncio
import logging
import os
from datetime import datetime
from typing import List

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)

MAINTENANCE_FLAG = "data/maintenance.txt"
VALID_SEGMENTS = ("all", "free_only", "premium_only", "inactive_7d", "inactive_30d")
VALID_SUBSCRIBE_TYPES = (
    "file_processed", "premium_granted", "credits_added", "code_redeemed",
    "limit_hit", "error", "new_user", "security_rejection",
)


def _admin_guard(config):
    """Decorator to restrict commands to admin users."""
    def decorator(fn):
        async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
            user_id = update.effective_user.id
            if user_id not in config.admin_ids:
                from bot.db.queries import log_activity
                await log_activity(user_id, "admin_action", f"unauthorized attempt: {fn.__name__}")
                logger.warning(f"Non-admin {user_id} tried admin command {fn.__name__}")
                return
            return await fn(update, context)
        return wrapper
    return decorator


def register_admin_handlers(app, config):
    """Register all admin handlers on the PTB Application."""
    from telegram.ext import CommandHandler, CallbackQueryHandler

    def guard(fn):
        return _admin_guard(config)(fn)

    app.add_handler(CommandHandler("admin", guard(admin_dashboard)))
    app.add_handler(CommandHandler("addpremium", guard(add_premium)))
    app.add_handler(CommandHandler("revokepremium", guard(revoke_premium_cmd)))
    app.add_handler(CommandHandler("grantlifetime", guard(grant_lifetime_cmd)))
    app.add_handler(CommandHandler("revokelifetime", guard(revoke_lifetime_cmd)))
    app.add_handler(CommandHandler("addcredits", guard(add_credits_cmd)))
    app.add_handler(CommandHandler("setpremiumtype", guard(set_premium_type_cmd)))
    app.add_handler(CommandHandler("gencode", guard(gen_code_cmd)))
    app.add_handler(CommandHandler("broadcast", guard(broadcast_cmd)))
    app.add_handler(CommandHandler("schedule_broadcast", guard(schedule_broadcast_cmd)))
    app.add_handler(CommandHandler("userstats", guard(user_stats_cmd)))
    app.add_handler(CommandHandler("setlimit", guard(set_limit_cmd)))
    app.add_handler(CommandHandler("maintenance", guard(maintenance_cmd)))
    app.add_handler(CommandHandler("activity", guard(activity_cmd)))
    app.add_handler(CommandHandler("subscribe", guard(subscribe_cmd)))
    app.add_handler(CommandHandler("unsubscribe", guard(unsubscribe_cmd)))
    app.add_handler(CallbackQueryHandler(broadcast_confirm_callback, pattern=r"^bcast:"))
    app.add_handler(CallbackQueryHandler(activity_page_callback, pattern=r"^actpage:"))


# ─────────────────────────────────────────────────────────────────────────────
# Dashboard
# ─────────────────────────────────────────────────────────────────────────────

async def admin_dashboard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.db.queries import get_stats, count_users_by_type
    from bot.utils.concurrency import get_shared_state

    stats = await get_stats()
    type_counts = await count_users_by_type()

    try:
        active_jobs = len([k for k in get_shared_state().keys()])
    except Exception:
        active_jobs = 0

    type_summary = " · ".join(f"{k}: {v}" for k, v in type_counts.items())

    await update.message.reply_text(
        "🖥 *Admin Dashboard*\n\n"
        f"👥 Total users: *{stats['total_users']}*\n"
        f"📁 Extractions today: *{stats['extractions_today']}*\n"
        f"📁 Extractions this week: *{stats['extractions_week']}*\n"
        f"💎 Premium users: *{stats['premium_count']}*\n"
        f"🔴 Errors today: *{stats['errors_today']}*\n"
        f"⚙️ Active jobs: *{active_jobs}*\n\n"
        f"*Tier breakdown:* {type_summary}",
        parse_mode="MarkdownV2",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Premium management
# ─────────────────────────────────────────────────────────────────────────────

async def add_premium(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Usage: /addpremium <user_id> [days]"); return
    try:
        target_id = int(context.args[0])
        days = int(context.args[1]) if len(context.args) > 1 else 30
    except ValueError:
        await update.message.reply_text("Invalid user_id or days."); return

    from bot.db.queries import grant_premium, log_admin_action
    await grant_premium(target_id, days)
    await log_admin_action(update.effective_user.id, "addpremium", target_id, f"{days} days")
    await update.message.reply_text(f"✅ User {target_id} granted {days}-day premium.")


async def revoke_premium_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Usage: /revokepremium <user_id>"); return
    try:
        target_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Invalid user_id."); return

    from bot.premium.manager import revoke_user_premium
    await revoke_user_premium(target_id, update.effective_user.id)
    await update.message.reply_text(f"✅ Premium revoked for user {target_id}.")


async def grant_lifetime_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Usage: /grantlifetime <user_id>"); return
    try:
        target_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Invalid user_id."); return

    from bot.premium.manager import grant_lifetime_premium
    await grant_lifetime_premium(target_id, update.effective_user.id)
    await update.message.reply_text(f"✅ Lifetime premium granted to user {target_id}.")


async def revoke_lifetime_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Usage: /revokelifetime <user_id>"); return
    try:
        target_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Invalid user_id."); return

    from bot.premium.manager import revoke_user_premium
    await revoke_user_premium(target_id, update.effective_user.id)
    await update.message.reply_text(f"✅ Lifetime premium revoked for user {target_id} \\(reverted to free\\)\\.", parse_mode="MarkdownV2")


async def add_credits_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if len(context.args) < 2:
        await update.message.reply_text("Usage: /addcredits <user_id> <n>"); return
    try:
        target_id = int(context.args[0])
        n = int(context.args[1])
    except ValueError:
        await update.message.reply_text("Invalid user_id or amount."); return

    from bot.premium.manager import add_user_credits
    await add_user_credits(target_id, n, update.effective_user.id)
    await update.message.reply_text(f"✅ Added {n} credits to user {target_id}.")


async def set_premium_type_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if len(context.args) < 2:
        await update.message.reply_text("Usage: /setpremiumtype <user_id> <type>\nTypes: free, trial, paid, lifetime, credits"); return
    try:
        target_id = int(context.args[0])
        ptype = context.args[1].lower()
    except (ValueError, IndexError):
        await update.message.reply_text("Invalid args."); return

    from bot.premium.manager import set_user_premium_type
    try:
        await set_user_premium_type(target_id, ptype, update.effective_user.id)
        await update.message.reply_text(f"✅ User {target_id} premium_type set to {ptype}.")
    except ValueError as e:
        await update.message.reply_text(f"❌ {e}")


# ─────────────────────────────────────────────────────────────────────────────
# Code generation
# ─────────────────────────────────────────────────────────────────────────────

async def gen_code_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        n = int(context.args[0]) if context.args else 1
        n = min(n, 50)  # Cap at 50 per command
    except ValueError:
        await update.message.reply_text("Usage: /gencode [n]"); return

    from bot.premium.manager import generate_codes
    codes = await generate_codes(n, update.effective_user.id)
    code_list = "\n".join(f"`{c}`" for c in codes)
    await update.message.reply_text(
        f"🔑 *{n} Premium Code(s) Generated:*\n\n{code_list}\n\n"
        f"Share these with users\\. Each code activates 30 days of premium\\.",
        parse_mode="MarkdownV2",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Broadcast
# ─────────────────────────────────────────────────────────────────────────────

async def broadcast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if len(context.args) < 2:
        await update.message.reply_text(
            "Usage: /broadcast <segment> <message>\n"
            f"Segments: {', '.join(VALID_SEGMENTS)}"
        )
        return

    segment = context.args[0].lower()
    if segment not in VALID_SEGMENTS:
        await update.message.reply_text(f"Invalid segment. Use: {', '.join(VALID_SEGMENTS)}"); return

    message = " ".join(context.args[1:])

    from bot.db.queries import get_users_by_segment
    users = await get_users_by_segment(segment)
    # Exclude promo opt-outs
    recipients = [u for u in users if not u.get("promo_opt_out")]

    keyboard = [
        [
            InlineKeyboardButton(f"✅ Send to {len(recipients)} users", callback_data=f"bcast:confirm:{segment}"),
            InlineKeyboardButton("❌ Cancel", callback_data="bcast:cancel"),
        ]
    ]
    # Store message for callback
    context.bot_data[f"bcast_msg_{update.effective_user.id}"] = message

    await update.message.reply_text(
        f"📢 *Broadcast Preview*\n\n"
        f"Segment: *{segment}*\n"
        f"Recipients: *{len(recipients)}* users\n\n"
        f"Message:\n{message[:500]}",
        parse_mode="MarkdownV2",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def broadcast_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    parts = query.data.split(":", 2)
    if parts[1] == "cancel":
        await query.edit_message_text("Broadcast cancelled.")
        return

    admin_id = query.from_user.id
    segment = parts[2]
    message = context.bot_data.pop(f"bcast_msg_{admin_id}", None)
    if not message:
        await query.edit_message_text("⚠️ Message expired. Please run /broadcast again.")
        return

    from bot.db.queries import get_users_by_segment
    users = await get_users_by_segment(segment)
    recipients = [u for u in users if not u.get("promo_opt_out")]

    await query.edit_message_text(f"📤 Sending to {len(recipients)} users...")

    sent = 0
    failed = 0
    for user in recipients:
        try:
            await context.bot.send_message(user["telegram_id"], message)
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)  # Rate limit: 20 msgs/sec max

    await context.bot.send_message(
        admin_id,
        f"✅ Broadcast complete: {sent} sent, {failed} failed.",
    )


# ─────────────────────────────────────────────────────────────────────────────
# User stats
# ─────────────────────────────────────────────────────────────────────────────

async def user_stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Usage: /userstats <user_id>"); return
    try:
        target_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Invalid user_id."); return

    from bot.db.queries import get_or_create_user, get_user_history
    user = await get_or_create_user(target_id)
    history = await get_user_history(target_id, limit=5)

    hist_lines = "\n".join(
        f"  - {h.get('file_name','?')[:25]} ({h.get('timestamp','')[:16]})"
        for h in history
    ) or "  None"

    await update.message.reply_text(
        f"👤 User: {target_id}\n"
        f"Type: {user.get('premium_type')}\n"
        f"Credits: {user.get('credits_remaining', 0)}\n"
        f"Daily count: {user.get('daily_count', 0)}\n"
        f"Last active: {(user.get('last_active') or '')[:16]}\n"
        f"Promo opt-out: {bool(user.get('promo_opt_out'))}\n\n"
        f"Last 5 extractions:\n{hist_lines}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Per-user limit override
# ─────────────────────────────────────────────────────────────────────────────

async def set_limit_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if len(context.args) < 2:
        await update.message.reply_text("Usage: /setlimit <user_id> <n>"); return
    try:
        target_id = int(context.args[0])
        n = int(context.args[1])
    except ValueError:
        await update.message.reply_text("Invalid args."); return

    # Store per-user limit override in bot_data (in-memory, resets on restart)
    # For persistence: add a custom_daily_limit column to users table
    if "user_limits" not in context.bot_data:
        context.bot_data["user_limits"] = {}
    context.bot_data["user_limits"][target_id] = n
    await update.message.reply_text(f"✅ Daily limit for user {target_id} set to {n}.")


# ─────────────────────────────────────────────────────────────────────────────
# Maintenance mode
# ─────────────────────────────────────────────────────────────────────────────

async def maintenance_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Usage: /maintenance <on|off>"); return

    mode = context.args[0].lower()
    os.makedirs("data", exist_ok=True)

    if mode == "on":
        with open(MAINTENANCE_FLAG, "w") as f:
            f.write(datetime.utcnow().isoformat())
        await update.message.reply_text("🔧 Maintenance mode ENABLED. File processing is paused.")
    elif mode == "off":
        if os.path.exists(MAINTENANCE_FLAG):
            os.remove(MAINTENANCE_FLAG)
        await update.message.reply_text("✅ Maintenance mode DISABLED. Bot is operational.")
    else:
        await update.message.reply_text("Usage: /maintenance on|off")


# ─────────────────────────────────────────────────────────────────────────────
# Activity log viewer
# ─────────────────────────────────────────────────────────────────────────────

async def activity_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    action_type = args[0] if len(args) > 0 else None
    user_id_filter = int(args[1]) if len(args) > 1 and args[1].isdigit() else None
    days = int(args[2]) if len(args) > 2 and args[2].isdigit() else None

    await _send_activity_page(update, context, action_type, user_id_filter, days, offset=0)


async def activity_page_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    # Format: actpage:<action_type_or_none>:<user_id_or_none>:<days_or_none>:<offset>
    parts = query.data.split(":")
    action_type = parts[1] if parts[1] != "None" else None
    user_id_filter = int(parts[2]) if parts[2] != "None" else None
    days = int(parts[3]) if parts[3] != "None" else None
    offset = int(parts[4])
    await _send_activity_page(update, context, action_type, user_id_filter, days, offset)


async def _send_activity_page(update, context, action_type, user_id_filter, days, offset):
    from bot.db.queries import get_activity_log

    PAGE_SIZE = 10
    rows, total = await get_activity_log(action_type, user_id_filter, days, PAGE_SIZE, offset)

    if not rows:
        msg = "📋 No activity log entries found."
        if hasattr(update, "callback_query") and update.callback_query:
            await update.callback_query.edit_message_text(msg)
        else:
            await update.message.reply_text(msg)
        return

    lines = [f"📋 *Activity Log* (page {offset//PAGE_SIZE + 1}, total: {total})\n"]
    for row in rows:
        ts = (row.get("timestamp") or "")[:16]
        uid = row.get("user_id", "—")
        atype = row.get("action_type", "")
        detail = (row.get("detail") or "")[:40]
        lines.append(f"`{ts}` | {uid} | *{atype}*\n  {detail}")

    nav_buttons = []
    if offset > 0:
        nav_buttons.append(InlineKeyboardButton("◀ Prev", callback_data=f"actpage:{action_type}:{user_id_filter}:{days}:{offset - PAGE_SIZE}"))
    if offset + PAGE_SIZE < total:
        nav_buttons.append(InlineKeyboardButton("Next ▶", callback_data=f"actpage:{action_type}:{user_id_filter}:{days}:{offset + PAGE_SIZE}"))

    keyboard = [nav_buttons] if nav_buttons else []
    markup = InlineKeyboardMarkup(keyboard) if keyboard else None
    text = "\n".join(lines)

    try:
        if hasattr(update, "callback_query") and update.callback_query:
            await update.callback_query.edit_message_text(text, parse_mode="MarkdownV2", reply_markup=markup)
        else:
            await update.message.reply_text(text, parse_mode="MarkdownV2", reply_markup=markup)
    except Exception:
        if hasattr(update, "callback_query") and update.callback_query:
            await update.callback_query.edit_message_text(text, reply_markup=markup)
        else:
            await update.message.reply_text(text, reply_markup=markup)


# ─────────────────────────────────────────────────────────────────────────────
# Admin notification subscriptions
# ─────────────────────────────────────────────────────────────────────────────

async def subscribe_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        supported = ", ".join(f"`{t}`" for t in VALID_SUBSCRIBE_TYPES)
        await update.message.reply_text(
            f"Usage: /subscribe \\<action\\_type\\>\n\nTypes: {supported}",
            parse_mode="MarkdownV2",
        )
        return

    atype = context.args[0].lower()
    if atype not in VALID_SUBSCRIBE_TYPES:
        await update.message.reply_text(f"Unknown type. Valid: {', '.join(VALID_SUBSCRIBE_TYPES)}")
        return

    from bot.db.queries import subscribe_admin
    await subscribe_admin(update.effective_user.id, atype)
    await update.message.reply_text(f"✅ Subscribed to *{atype}* events\\.", parse_mode="MarkdownV2")


async def unsubscribe_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Usage: /unsubscribe <action_type>"); return

    from bot.db.queries import unsubscribe_admin
    await unsubscribe_admin(update.effective_user.id, context.args[0].lower())
    await update.message.reply_text(f"✅ Unsubscribed from *{context.args[0]}* events\\.", parse_mode="MarkdownV2")


# ─────────────────────────────────────────────────────────────────────────────
# Scheduled broadcast (Task 16)
# ─────────────────────────────────────────────────────────────────────────────

async def schedule_broadcast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    /schedule_broadcast <ISO_datetime> <segment> <message>
    Example: /schedule_broadcast 2026-07-04T10:00:00 free_only Happy July 4th!
    """
    if len(context.args) < 3:
        await update.message.reply_text(
            "Usage: /schedule_broadcast <ISO_datetime> <segment> <message>\n"
            f"Segments: {', '.join(VALID_SEGMENTS)}\n"
            "Datetime format: YYYY-MM-DDTHH:MM:SS (UTC)"
        )
        return

    scheduled_for = context.args[0]
    segment = context.args[1].lower()
    message = " ".join(context.args[2:])

    if segment not in VALID_SEGMENTS:
        await update.message.reply_text(f"Invalid segment. Use: {', '.join(VALID_SEGMENTS)}")
        return

    # Validate datetime
    try:
        datetime.fromisoformat(scheduled_for)
    except ValueError:
        await update.message.reply_text("Invalid datetime format. Use: YYYY-MM-DDTHH:MM:SS")
        return

    from bot.db.queries import create_scheduled_notification
    notif_id = await create_scheduled_notification(
        target_segment=segment,
        message=message,
        scheduled_for=scheduled_for,
        created_by=update.effective_user.id,
    )

    await update.message.reply_text(
        f"✅ Broadcast scheduled (ID: {notif_id})\n"
        f"Segment: {segment}\n"
        f"Fires at: {scheduled_for} UTC"
    )
