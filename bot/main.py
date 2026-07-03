"""
Entry point for Telegram Text Extractor Bot.

Usage:
    python -m bot.main

Reads configuration from environment variables (see .env.example).
"""

import asyncio
import logging
import os
import sys
from pathlib import Path

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters,
)

from bot.config import load_config
from bot.utils.logger import setup_logging


async def _run_bot(config) -> None:
    """Async entrypoint: initializes DB, pool, handlers, and runs the bot."""
    logger = logging.getLogger(__name__)

    # ── Database ──────────────────────────────────────────────────────────────
    from bot.db.database import initialize_db, close_db
    await initialize_db(config.db_path)

    # ── Concurrency pool ──────────────────────────────────────────────────────
    from bot.utils.concurrency import initialize_pool, orphan_reaper_task, get_shared_state
    initialize_pool(config)

    # ── Build PTB Application ─────────────────────────────────────────────────
    builder = Application.builder().token(config.bot_token)
    if config.local_api_server_url:
        builder = builder.base_url(config.local_api_server_url)
    app = builder.build()

    # Store config and shared_state in bot_data for handler access
    app.bot_data["config"] = config
    app.bot_data["shared_state"] = get_shared_state()

    # ── Register handlers ─────────────────────────────────────────────────────
    from bot.handlers.command_handler import (
        start_command, help_command, language_command, me_command,
        history_command, history_view_callback, deletehistory_command,
        deletehistory_callback, cancel_command, unsubscribe_promos_command,
        redeem_command, formats_command, formats_callback,
    )
    from bot.handlers.file_handler import handle_file, handle_format_callback
    from bot.handlers.admin_handler import register_admin_handlers

    # User commands
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("language", language_command))
    app.add_handler(CommandHandler("me", me_command))
    app.add_handler(CommandHandler("history", history_command))
    app.add_handler(CommandHandler("deletehistory", deletehistory_command))
    app.add_handler(CommandHandler("cancel", cancel_command))
    app.add_handler(CommandHandler("unsubscribe_promos", unsubscribe_promos_command))
    app.add_handler(CommandHandler("redeem", redeem_command))
    app.add_handler(CommandHandler("formats", formats_command))

    # Callback queries
    app.add_handler(CallbackQueryHandler(history_view_callback, pattern=r"^hist:"))
    app.add_handler(CallbackQueryHandler(deletehistory_callback, pattern=r"^delhistory:"))
    app.add_handler(CallbackQueryHandler(formats_callback, pattern=r"^setfmt:"))
    app.add_handler(CallbackQueryHandler(handle_format_callback, pattern=r"^fmt:"))

    # File handler (documents + photos)
    app.add_handler(MessageHandler(filters.Document.ALL | filters.PHOTO, handle_file))

    # Admin handlers
    register_admin_handlers(app, config)

    # ── Error handler with debounced admin alerts ─────────────────────────────
    from bot.utils.logger import make_error_handler
    app.add_error_handler(make_error_handler(config))

    # ── Post-update middleware ─────────────────────────────────────────────────
    # PTB v21 doesn't have assignable post_update — we use a low-priority handler instead
    from bot.middleware import update_last_active_handler
    app.add_handler(update_last_active_handler(), group=-1)

    # ── Background tasks ──────────────────────────────────────────────────────
    async def run_background_tasks():
        """Start all background tasks after the bot is running."""
        from bot.utils.broadcast import scheduled_broadcast_task
        reaper = asyncio.create_task(orphan_reaper_task(config))
        cleanup = asyncio.create_task(_periodic_cleanup_task(config))
        broadcast = asyncio.create_task(scheduled_broadcast_task(app))
        await asyncio.gather(reaper, cleanup, broadcast)

    logger.info("All handlers registered")
    logger.info(f"Admin IDs: {config.admin_ids}")
    logger.info(f"Max workers: {config.max_workers}, timeout: {config.job_timeout_seconds}s")

    # ── Run ───────────────────────────────────────────────────────────────────
    try:
        if config.webhook_mode:
            from aiohttp import web

            async def _health(request):
                return web.Response(text="OK", status=200)

            webhook_path = f"/webhook/{config.bot_token}"
            full_webhook_url = f"{config.webhook_url.rstrip('/')}{webhook_path}"

            aio_app = web.Application()
            aio_app.router.add_get("/health", _health)

            runner = web.AppRunner(aio_app)
            await runner.setup()
            site = web.TCPSite(runner, "0.0.0.0", config.webhook_port)
            await site.start()

            logger.info(f"Health endpoint: http://0.0.0.0:{config.webhook_port}/health")

            async with app:
                await app.start()
                bg_task = asyncio.create_task(run_background_tasks())
                await app.bot.set_webhook(url=full_webhook_url)
                await app.updater.start_webhook(
                    listen="0.0.0.0",
                    port=config.webhook_port,
                    url_path=webhook_path,
                    webhook_url=full_webhook_url,
                )
                logger.info(f"Bot running in webhook mode: {full_webhook_url}")
                await asyncio.Event().wait()  # Block until interrupted
        else:
            async with app:
                await app.start()
                bg_task = asyncio.create_task(run_background_tasks())
                await app.updater.start_polling(
                    allowed_updates=Update.ALL_TYPES,
                    drop_pending_updates=True,
                )
                logger.info("Bot running in polling mode")
                await asyncio.Event().wait()  # Block until interrupted

    finally:
        bg_task.cancel()
        await close_db()
        from bot.utils.concurrency import shutdown_pool
        shutdown_pool()


async def _periodic_cleanup_task(config) -> None:
    """
    Runs every hour. Purges old history and activity log entries.
    Fix #6: Uses ACTIVITY_LOG_EXPIRY_DAYS from config.
    """
    logger = logging.getLogger(__name__)
    while True:
        await asyncio.sleep(3600)  # Every hour
        try:
            from bot.db.queries import purge_old_history, purge_old_activity_log, cleanup_old_burst_events

            deleted_history = await purge_old_history(config.history_expiry_days)
            deleted_log = await purge_old_activity_log(config.activity_log_expiry_days)
            await cleanup_old_burst_events(window_seconds=120)

            if deleted_history or deleted_log:
                logger.info(
                    f"Cleanup: purged {deleted_history} history rows, "
                    f"{deleted_log} activity log rows"
                )
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.error(f"Periodic cleanup error: {e}", exc_info=True)


def main() -> None:
    """Bootstrap and run the bot."""
    setup_logging(log_dir="logs")
    logger = logging.getLogger(__name__)

    try:
        config = load_config()
    except ValueError as e:
        logger.critical(f"Configuration error: {e}")
        raise SystemExit(1)

    logger.info("Telegram Text Extractor Bot starting...")
    logger.info(f"Mode: {'webhook' if config.webhook_mode else 'polling'}")
    logger.info(f"Effective max premium MB: {config.effective_max_premium_mb}")

    # Ensure data directory exists
    Path(config.db_path).parent.mkdir(parents=True, exist_ok=True)
    Path("logs").mkdir(exist_ok=True)

    try:
        asyncio.run(_run_bot(config))
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")


if __name__ == "__main__":
    main()
