"""
File handler: full orchestration of the extraction pipeline.

Fix #3: finally: del shared_state[job_id] — cleanup on ALL exit paths
Fix #4: explicit except JobTimeoutError — user message + credit refund

⚠️ ALL database calls happen in this file (main process).
   Workers return plain ExtractionResult only.
"""

import asyncio
import json
import logging
import os
import tempfile
import uuid
from pathlib import Path
from typing import Optional

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, CallbackQueryHandler

logger = logging.getLogger(__name__)

# Maintenance mode flag file
MAINTENANCE_FLAG = "data/maintenance.txt"


async def _send_message_safe(bot, chat_id, text, **kwargs):
    """Send a Telegram message, falling back to plain text if MarkdownV2 fails."""
    try:
        return await bot.send_message(chat_id, text, **kwargs)
    except Exception as exc:
        if kwargs.get("parse_mode") == "MarkdownV2":
            logger.warning("Telegram markdown send failed, retrying as plain text: %s", exc)
            kwargs.pop("parse_mode", None)
            return await bot.send_message(chat_id, text, **kwargs)
        raise


def _create_format_token(file_hash: str) -> str:
    """Create a short callback token for a file hash."""
    return uuid.uuid4().hex[:16]


async def handle_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Receive a document or photo, run the full extraction pipeline."""
    config = context.bot_data["config"]
    shared_state = context.bot_data["shared_state"]

    # Check maintenance mode
    if os.path.exists(MAINTENANCE_FLAG):
        await update.message.reply_text(
            "🔧 The bot is currently under maintenance. Please try again soon."
        )
        return

    user = update.effective_user
    user_id = user.id
    msg = update.message

    # ── Get file info from Telegram ──────────────────────────────────────────
    tg_file = None
    file_name = "file"
    file_size = 0

    if msg.document:
        tg_file = msg.document
        file_name = tg_file.file_name or "document"
        file_size = tg_file.file_size or 0
    elif msg.photo:
        tg_file = msg.photo[-1]  # Largest size
        file_name = "photo.jpg"
        file_size = tg_file.file_size or 0
    else:
        return

    # ── Early size check (before downloading) ────────────────────────────────
    from bot.security.file_validator import check_file_size, SecurityError
    from bot.db.queries import get_or_create_user

    db_user = await get_or_create_user(user_id, user.username)
    premium_type = db_user.get("premium_type", "free")
    is_premium = premium_type in ("paid", "lifetime", "credits", "trial")
    max_mb = config.effective_max_premium_mb if is_premium else config.max_free_mb

    try:
        check_file_size(file_size, max_mb)
    except SecurityError as e:
        await msg.reply_text(str(e))
        return

    # ── Download to temp dir ──────────────────────────────────────────────────
    status_msg = await msg.reply_text("⬇️ Downloading...")
    temp_dir = tempfile.mkdtemp(prefix="extractor_")
    local_path = os.path.join(temp_dir, file_name)
    extract_dir: Optional[str] = None

    try:
        tg_file_obj = await context.bot.get_file(tg_file.file_id)
        await tg_file_obj.download_to_drive(local_path)
    except Exception as e:
        await status_msg.edit_text(f"❌ Download failed: {str(e)[:200]}")
        _cleanup(temp_dir)
        return

    # ── Security gate ─────────────────────────────────────────────────────────
    from bot.security.file_validator import validate_file_mime
    from bot.security.zip_guard import validate_zip_file, safe_extract_zip
    from bot.db.queries import log_activity

    try:
        detected_mime = validate_file_mime(local_path)
    except SecurityError as e:
        await status_msg.edit_text(f"🛡️ {str(e)}")
        await log_activity(user_id, "security_rejection", str(e)[:200])
        _cleanup(temp_dir)
        return

    # ZIP: validate + extract in main process
    if detected_mime in ("application/zip", "application/x-zip-compressed"):
        try:
            validate_zip_file(local_path, config.to_worker_dict())
            extract_dir = tempfile.mkdtemp(prefix="zip_extract_")
            safe_extract_zip(local_path, Path(extract_dir), config.to_worker_dict())
        except SecurityError as e:
            await status_msg.edit_text(f"🛡️ {str(e)}")
            await log_activity(user_id, "security_rejection", str(e)[:200])
            _cleanup(temp_dir)
            if extract_dir:
                _cleanup(extract_dir)
            return

    # ── File hash cache check ─────────────────────────────────────────────────
    from bot.utils.hasher import hash_file
    from bot.db.queries import get_history_by_hash, increment_daily_count, save_history

    file_hash = hash_file(local_path)
    cached = await get_history_by_hash(user_id, file_hash)

    if cached:
        await status_msg.edit_text("⚡ Retrieved from cache")
        await increment_daily_count(user_id)  # Cache hits still count as a use
        await log_activity(user_id, "file_processed", f"cache_hit file={file_name}", tier=premium_type)

        # Reconstruct and send cached result
        from bot.pipelines.base import ExtractionResult
        from bot.formatter.telegram_formatter import format_result

        result = ExtractionResult(
            text=cached["extracted_text"] or "",
            links=cached["extracted_links"] or [],
            tables=cached["extracted_tables"] or [],
            language=cached["language"],
            confidence=cached["confidence"] or 0.0,
            engine_used=cached["engine_used"],
            page_count=cached["page_count"] or 1,
            file_hash=file_hash,
            file_type=detected_mime,
        )

        user_lang = db_user.get("language", "auto")
        messages = format_result(result, user_lang, config.ocr_confidence_threshold)
        for m in messages:
            await _send_message_safe(
                context.bot,
                update.effective_chat.id,
                m,
                parse_mode="MarkdownV2",
                disable_web_page_preview=True,
            )

        _cleanup(temp_dir)
        if extract_dir:
            _cleanup(extract_dir)
        return

    # ── Premium + burst check ─────────────────────────────────────────────────
    from bot.premium.checker import check_and_reserve

    allowed, reason = await check_and_reserve(db_user, file_size, config)
    if not allowed:
        await status_msg.edit_text(reason)
        _cleanup(temp_dir)
        if extract_dir:
            _cleanup(extract_dir)
        return

    credits_reserved = (premium_type == "credits")

    # ── Run extraction pipeline ───────────────────────────────────────────────
    from bot.utils.concurrency import run_in_executor, JobTimeoutError, get_shared_state
    from bot.utils.progress import ProgressMessage, register_job, unregister_job

    job_id = str(uuid.uuid4())
    shared_state = get_shared_state()
    register_job(user_id, job_id, shared_state)

    progress_msg = ProgressMessage(status_msg, job_id, shared_state)
    progress_msg.start_poller()

    result = None

    try:
        pipeline_fn, pipeline_args = _select_pipeline(
            detected_mime, local_path, extract_dir, config, job_id, shared_state,
            user_lang=db_user.get("language", "auto"),
        )
        result = await run_in_executor(pipeline_fn, *pipeline_args, timeout=config.job_timeout_seconds)

    except JobTimeoutError:
        # Fix #4: Explicit timeout handling
        await progress_msg.update(
            "⏱ Processing timed out. The file may be too large or complex. "
            "Please try a smaller file."
        )
        if credits_reserved:
            from bot.db.queries import refund_credit
            await refund_credit(user_id)
        await log_activity(user_id, "error", f"job_timeout file={file_name}", tier=premium_type)
        return

    except Exception as e:
        logger.error(f"Pipeline error for user {user_id}: {e}", exc_info=True)
        await progress_msg.update(f"❌ Processing failed: {str(e)[:200]}")
        if credits_reserved:
            from bot.db.queries import refund_credit
            await refund_credit(user_id)
        await log_activity(user_id, "error", f"{str(e)[:200]} file={file_name}", tier=premium_type)
        return

    finally:
        # Fix #3: ALWAYS clean up shared_state regardless of exit path
        progress_msg.stop_poller()
        unregister_job(user_id)
        try:
            if job_id in shared_state:
                del shared_state[job_id]
        except Exception:
            pass
        _cleanup(temp_dir)
        if extract_dir:
            _cleanup(extract_dir)

    if result is None:
        return

    # ── Stream result with live-typing effect ────────────────────────────────
    from bot.utils.streaming import StreamingMessage, stream_extraction_result
    from bot.formatter.telegram_formatter import format_result

    user_lang = db_user.get("language", "auto")

    # Use streaming for single-page results (more engaging UX)
    # Fall back to sectioned messages for multi-page (would be too long to stream in one message)
    if result.page_count <= 3 and len(result.text or "") <= 3500:
        # Stream into the existing status message
        streaming_msg = StreamingMessage(status_msg)
        await streaming_msg.start("✅ Done\\! Preparing your results\\.\\.\\.")
        await asyncio.sleep(0.3)
        await stream_extraction_result(streaming_msg, result, user_lang)
    else:
        # Multi-page: send sectioned messages (streaming would be too long)
        try:
            await status_msg.edit_text("✅ Done\\! Sending results\\.\\.\\.", parse_mode="MarkdownV2")
        except Exception:
            pass
        messages = format_result(result, user_lang, config.ocr_confidence_threshold)
        for m in messages:
            try:
                await context.bot.send_message(
                    update.effective_chat.id, m, parse_mode="MarkdownV2",
                    disable_web_page_preview=True,
                )
            except Exception:
                await context.bot.send_message(update.effective_chat.id, m)

    # Format choice keyboard
    token = _create_format_token(file_hash)
    if "format_tokens" not in context.bot_data:
        context.bot_data["format_tokens"] = {}
    context.bot_data["format_tokens"][token] = file_hash

    keyboard = [
        [
            InlineKeyboardButton("📄 Text file", callback_data=f"fmt:txt:{token}"),
            InlineKeyboardButton("🗂 JSON file", callback_data=f"fmt:json:{token}"),
        ]
    ]
    await _send_message_safe(
        context.bot,
        update.effective_chat.id,
        "📥 *Download extracted data:*",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="MarkdownV2",
    )

    # ── Save to history ────────────────────────────────────────────────────────
    await save_history(
        user_id=user_id,
        file_hash=file_hash,
        file_name=file_name,
        file_type=detected_mime,
        extracted_text=result.text,
        extracted_links=result.links,
        extracted_tables=result.tables,
        confidence=result.confidence,
        engine_used=result.engine_used,
        page_count=result.page_count,
        language=result.language,
    )
    await log_activity(
        user_id, "file_processed",
        f"engine={result.engine_used} pages={result.page_count} file={file_name}",
        tier=premium_type,
    )


async def handle_format_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle inline keyboard callbacks for file format download requests."""
    query = update.callback_query
    await query.answer()

    parts = query.data.split(":", 2)
    if len(parts) != 3 or parts[0] != "fmt":
        return

    fmt = parts[1]   # "txt" or "json"
    token = parts[2]
    user_id = query.from_user.id

    file_hash = context.bot_data.get("format_tokens", {}).get(token)
    if not file_hash:
        await query.edit_message_text("⚠️ Download token expired or invalid. Please re-run the extraction.")
        return

    from bot.db.queries import get_history_by_hash
    from bot.pipelines.base import ExtractionResult
    from bot.formatter.file_formatter import generate_txt, generate_json

    cached = await get_history_by_hash(user_id, file_hash)
    if not cached:
        await query.edit_message_text("⚠️ Extraction data not found. Please re-upload the file.")
        return

    result = ExtractionResult(
        text=cached["extracted_text"] or "",
        links=cached["extracted_links"] or [],
        tables=cached["extracted_tables"] or [],
        language=cached["language"],
        confidence=cached["confidence"] or 0.0,
        engine_used=cached["engine_used"],
        page_count=cached["page_count"] or 1,
        file_hash=file_hash,
    )

    if fmt == "txt":
        content = generate_txt(result)
        fname = "extracted.txt"
    else:
        content = generate_json(result)
        fname = "extracted.json"

    from io import BytesIO
    bio = BytesIO(content.encode("utf-8"))
    bio.name = fname
    await context.bot.send_document(update.effective_chat.id, bio, filename=fname)


def _select_pipeline(mime: str, local_path: str, extract_dir: Optional[str], config, job_id: str, shared_state, user_lang: str):
    """Select and return the appropriate pipeline function and its arguments."""
    worker_config = config.to_worker_dict()

    if mime.startswith("image/"):
        from bot.pipelines.image_pipeline import extract_image
        return extract_image, (local_path, worker_config, job_id, shared_state)

    if mime == "application/pdf":
        from bot.pipelines.pdf_pipeline import extract_pdf
        return extract_pdf, (local_path, worker_config, job_id, shared_state, user_lang)

    if mime in ("application/zip", "application/x-zip-compressed"):
        from bot.pipelines.zip_pipeline import extract_zip
        return extract_zip, (extract_dir, worker_config, job_id, shared_state, 0, user_lang)

    if any(x in mime for x in ("wordprocessingml", "spreadsheetml", "presentationml", "msword", "ms-excel", "ms-powerpoint")):
        from bot.pipelines.office_pipeline import extract_office
        return extract_office, (local_path, mime, worker_config, job_id, shared_state, user_lang)

    if mime in ("text/plain", "text/csv", "text/html", "application/csv"):
        from bot.pipelines.text_pipeline import extract_text_file
        return extract_text_file, (local_path, mime, worker_config, job_id, shared_state, user_lang)

    # Fallback: try as plain text
    from bot.pipelines.text_pipeline import extract_text_file
    return extract_text_file, (local_path, mime, worker_config, job_id, shared_state, user_lang)


def _cleanup(path: str) -> None:
    """Recursively remove a temp directory, ignoring errors."""
    import shutil
    try:
        shutil.rmtree(path, ignore_errors=True)
    except Exception:
        pass
