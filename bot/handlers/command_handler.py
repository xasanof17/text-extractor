"""
User-facing command handlers.

/start, /help, /language, /me, /history, /deletehistory,
/formats, /cancel, /unsubscribe_promos, /redeem
"""

import logging
from datetime import datetime

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)

SUPPORTED_LANGUAGES = [
    "auto", "en", "ar", "fr", "de", "es", "it", "pt", "ru",
    "zh", "ja", "ko", "tr", "nl", "pl", "uk", "hi", "fa",
]


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    await update.message.reply_text(
        f"👋 *Welcome, {user.first_name}\\!*\n\n"
        "I extract structured data from any file:\n"
        "📄 Text · 🔗 Links · 📊 Tables · 🖼 Images\n\n"
        "*Supported formats:*\n"
        "PDF · Images \\(JPG/PNG/WEBP\\) · Word · Excel · PowerPoint · ZIP · TXT · HTML\n\n"
        "*How to use:*\n"
        "Just send me a file and I'll extract everything automatically\\.\n\n"
        "*Commands:*\n"
        "/help — full command list\n"
        "/me — your account status\n"
        "/language — set preferred language\n"
        "/history — your extraction history\n",
        parse_mode="MarkdownV2",
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "*Available Commands*\n\n"
        "📁 *File Extraction*\n"
        "Just send any file — I'll handle it automatically\\.\n\n"
        "⚙️ *Settings*\n"
        "/language \\<code\\> — set language \\(e\\.g\\. `ar`, `en`, `auto`\\)\n"
        "/formats — choose default output format\n"
        "/unsubscribe\\_promos — opt out of promotional messages\n\n"
        "📜 *History*\n"
        "/history — view your last 10 extractions\n"
        "/deletehistory — delete all your extraction history\n\n"
        "👤 *Account*\n"
        "/me — your premium status and usage stats\n"
        "/redeem \\<code\\> — activate a premium access code\n"
        "/cancel — cancel an active extraction job\n",
        parse_mode="MarkdownV2",
    )


async def language_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        supported = ", ".join(f"`{lang}`" for lang in SUPPORTED_LANGUAGES[:10])
        await update.message.reply_text(
            f"*Usage:* /language \\<code\\>\n\n"
            f"*Examples:* {supported}, \\.\\.\\.\n\n"
            f"Use `auto` to detect language automatically\\.",
            parse_mode="MarkdownV2",
        )
        return

    lang = context.args[0].lower().strip()
    if lang not in SUPPORTED_LANGUAGES:
        await update.message.reply_text(
            f"❌ Unknown language code: `{lang}`\n"
            f"Use /language without arguments to see supported codes\\.",
            parse_mode="MarkdownV2",
        )
        return

    from bot.db.queries import update_language
    await update_language(update.effective_user.id, lang)
    label = "auto-detect" if lang == "auto" else lang.upper()
    await update.message.reply_text(f"✅ Language set to: *{label}*", parse_mode="MarkdownV2")


async def me_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.db.queries import get_or_create_user, get_user_history

    user_id = update.effective_user.id
    user = await get_or_create_user(user_id, update.effective_user.username)
    history = await get_user_history(user_id, limit=1000)
    total_files = len(history)
    ptype = user.get("premium_type", "free")

    # Build tier status line
    if ptype == "lifetime":
        tier_line = "✨ *Lifetime Premium*"
        limit_line = "No daily limits\\."
    elif ptype == "paid":
        expiry = user.get("premium_expiry", "")
        tier_line = "💎 *Premium*"
        limit_line = f"Expires: {expiry[:10] if expiry else 'unknown'}"
    elif ptype == "credits":
        credits = user.get("credits_remaining", 0)
        tier_line = "💳 *Credits Plan*"
        limit_line = f"Credits remaining: *{credits}*"
    elif ptype == "trial":
        tier_line = "🎁 *Trial*"
        limit_line = "Trial account"
    else:
        config = context.bot_data["config"]
        daily = user.get("daily_count", 0)
        tier_line = "🆓 *Free Plan*"
        limit_line = f"Today: {daily}/{config.daily_free_limit} files"

    lang = user.get("language", "auto")
    last_active = user.get("last_active", "")[:10] if user.get("last_active") else "Never"

    await update.message.reply_text(
        f"👤 *Your Account*\n\n"
        f"{tier_line}\n"
        f"{limit_line}\n\n"
        f"📁 Total extractions: *{total_files}*\n"
        f"🌐 Language: *{lang}*\n"
        f"📅 Last active: *{last_active}*\n\n"
        f"Use /redeem \\<code\\> to activate premium\\.",
        parse_mode="MarkdownV2",
    )


async def history_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.db.queries import get_user_history

    user_id = update.effective_user.id
    history = await get_user_history(user_id, limit=10)

    if not history:
        await update.message.reply_text("📭 No extraction history found\\. Send me a file to get started\\!", parse_mode="MarkdownV2")
        return

    lines = ["📜 *Your Last Extractions*\n"]
    for i, item in enumerate(history, 1):
        name = (item.get("file_name") or "unknown")[:30]
        ts = (item.get("timestamp") or "")[:16]
        file_type = (item.get("file_type") or "").split("/")[-1].upper()[:10]
        lines.append(f"{i}\\. `{name}` — {file_type} \\| {ts}")

    # Inline "View" buttons for each history item
    keyboard = [
        [InlineKeyboardButton(f"View #{i+1}", callback_data=f"hist:{item['id']}")]
        for i, item in enumerate(history)
    ]

    await update.message.reply_text(
        "\n".join(lines),
        parse_mode="MarkdownV2",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def history_view_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Re-send a formatted history item."""
    query = update.callback_query
    await query.answer()

    parts = query.data.split(":", 1)
    if len(parts) != 2:
        return
    history_id = int(parts[1])
    user_id = query.from_user.id

    from bot.db.queries import get_user_history
    from bot.pipelines.base import ExtractionResult
    from bot.formatter.telegram_formatter import format_result

    history = await get_user_history(user_id, limit=100)
    item = next((h for h in history if h["id"] == history_id), None)

    if not item:
        await query.edit_message_text("⚠️ History item not found.")
        return

    result = ExtractionResult(
        text=item["extracted_text"] or "",
        links=item["extracted_links"] or [],
        tables=item["extracted_tables"] or [],
        language=item["language"],
        confidence=item["confidence"] or 0.0,
        engine_used=item["engine_used"],
        page_count=item["page_count"] or 1,
        file_type=item["file_type"],
    )

    config = context.bot_data["config"]
    messages = format_result(result, confidence_threshold=config.ocr_confidence_threshold)
    for m in messages:
        try:
            await context.bot.send_message(update.effective_chat.id, m, parse_mode="MarkdownV2")
        except Exception:
            await context.bot.send_message(update.effective_chat.id, m)


async def deletehistory_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    keyboard = [
        [
            InlineKeyboardButton("✅ Yes, delete all", callback_data="delhistory:confirm"),
            InlineKeyboardButton("❌ Cancel", callback_data="delhistory:cancel"),
        ]
    ]
    await update.message.reply_text(
        "⚠️ Are you sure you want to delete *all* your extraction history?\n"
        "This cannot be undone\\.",
        parse_mode="MarkdownV2",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def deletehistory_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    if query.data == "delhistory:confirm":
        from bot.db.queries import delete_user_history, log_activity
        user_id = query.from_user.id
        deleted = await delete_user_history(user_id)
        await log_activity(user_id, "admin_action", f"user deleted own history: {deleted} rows")
        await query.edit_message_text(f"✅ Deleted {deleted} history item(s).")
    else:
        await query.edit_message_text("Cancelled.")


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.utils.progress import cancel_job, get_active_job
    from bot.utils.concurrency import get_shared_state

    user_id = update.effective_user.id
    shared_state = get_shared_state()

    if cancel_job(user_id, shared_state):
        await update.message.reply_text(
            "🛑 Cancellation requested\\. Your job will stop after the current page\\. "
            "The worker process will be cleaned up shortly\\.",
            parse_mode="MarkdownV2",
        )
    else:
        await update.message.reply_text("ℹ️ No active job to cancel\\.", parse_mode="MarkdownV2")


async def unsubscribe_promos_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.db.queries import set_promo_opt_out
    await set_promo_opt_out(update.effective_user.id, True)
    await update.message.reply_text(
        "✅ You've opted out of promotional messages\\.\n"
        "You'll still receive important service notifications \\(e\\.g\\. maintenance alerts\\)\\.\n\n"
        "To re\\-subscribe, contact the admin\\.",
        parse_mode="MarkdownV2",
    )


async def redeem_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text(
            "*Usage:* /redeem \\<access\\_code\\>\n\n"
            "You receive an access code from the bot admin to activate premium\\.",
            parse_mode="MarkdownV2",
        )
        return

    code = context.args[0].strip()
    user_id = update.effective_user.id

    from bot.premium.manager import redeem_code

    success = await redeem_code(code, user_id)
    if success:
        await update.message.reply_text(
            "🎉 *Premium activated\\!*\n\n"
            "Your account has been upgraded to *Premium* for 30 days\\.\n"
            "Use /me to see your new status\\.",
            parse_mode="MarkdownV2",
        )
    else:
        await update.message.reply_text(
            "❌ Invalid or already\\-used code\\. Please check the code and try again\\.",
            parse_mode="MarkdownV2",
        )


async def formats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    keyboard = [
        [InlineKeyboardButton("📨 Sectioned messages", callback_data="setfmt:sections")],
        [InlineKeyboardButton("📄 Text file (.txt)", callback_data="setfmt:txt")],
        [InlineKeyboardButton("🗂 JSON file (.json)", callback_data="setfmt:json")],
        [InlineKeyboardButton("📦 All formats", callback_data="setfmt:all")],
    ]
    await update.message.reply_text(
        "🎨 *Choose your default output format:*",
        parse_mode="MarkdownV2",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def formats_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    fmt = query.data.split(":")[1]
    labels = {
        "sections": "📨 Sectioned messages",
        "txt": "📄 Text file (.txt)",
        "json": "🗂 JSON file (.json)",
        "all": "📦 All formats",
    }
    # Store in user_data (session) — persistent storage can be added to DB later
    context.user_data["default_format"] = fmt
    await query.edit_message_text(f"✅ Default format set to: *{labels.get(fmt, fmt)}*", parse_mode="MarkdownV2")
