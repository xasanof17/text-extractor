"""
Entry point for Telegram Text Extractor Bot.

Usage:
    python -m bot.main

Reads configuration from environment variables (see .env.example).
Starts in long-polling mode by default, or webhook mode if WEBHOOK_MODE=true.
"""

import asyncio
import logging
import os
from pathlib import Path

from telegram import Update
from telegram.ext import Application, CommandHandler

from bot.config import load_config
from bot.utils.logger import setup_logging


async def _start_command(update: Update, context) -> None:
    """Stub /start handler — replaced in Task 11."""
    user = update.effective_user
    await update.message.reply_text(
        f"👋 Hello, {user.first_name}!\n\n"
        "I extract text, links, tables, and images from any file.\n\n"
        "📎 Send me a file to get started.\n\n"
        "Commands:\n"
        "/help — show all commands\n"
        "/me — your account status\n"
        "/history — your extraction history\n"
        "/language — set preferred language\n"
        "/cancel — cancel active job\n"
    )


async def _health_endpoint(request) -> None:
    """Minimal aiohttp health endpoint for Docker healthcheck and Railway/Render."""
    from aiohttp import web
    return web.Response(text="OK", status=200)


def _build_application(config) -> Application:
    """Construct and configure the PTB Application."""
    builder = Application.builder().token(config.bot_token)
    
    if config.local_api_server_url:
        builder = builder.base_url(config.local_api_server_url)
    
    app = builder.build()
    
    # Register stub handlers (Tasks 9–12 replace these)
    app.add_handler(CommandHandler("start", _start_command))

    return app


def main() -> None:
    """Bootstrap and run the bot."""
    # Setup logging first
    setup_logging(log_dir="logs")
    logger = logging.getLogger(__name__)

    # Load and validate config
    try:
        config = load_config()
    except ValueError as e:
        logger.critical(f"Configuration error: {e}")
        raise SystemExit(1)

    logger.info("Bot starting up...")
    logger.info(f"Admin IDs: {config.admin_ids}")
    logger.info(f"Max workers: {config.max_workers}")
    logger.info(f"Effective max premium MB: {config.effective_max_premium_mb}")
    logger.info(f"Mode: {'webhook' if config.webhook_mode else 'polling'}")

    # Ensure data directory exists
    Path(config.db_path).parent.mkdir(parents=True, exist_ok=True)

    app = _build_application(config)

    if config.webhook_mode:
        # Webhook mode — production (Railway, Render, etc.)
        from aiohttp import web

        async def _run_webhook() -> None:
            # Start aiohttp alongside PTB webhook receiver
            aio_app = web.Application()
            aio_app.router.add_get("/health", _health_endpoint)

            webhook_path = f"/webhook/{config.bot_token}"
            full_webhook_url = f"{config.webhook_url.rstrip('/')}{webhook_path}"

            await app.bot.set_webhook(url=full_webhook_url)

            runner = web.AppRunner(aio_app)
            await runner.setup()
            site = web.TCPSite(runner, "0.0.0.0", config.webhook_port)
            await site.start()

            logger.info(f"Webhook server started on port {config.webhook_port}")
            logger.info(f"Webhook URL: {full_webhook_url}")

            async with app:
                await app.start()
                await app.updater.start_webhook(
                    listen="0.0.0.0",
                    port=config.webhook_port,
                    url_path=webhook_path,
                    webhook_url=full_webhook_url,
                )
                logger.info("Bot started in webhook mode")
                # Run until interrupted
                await asyncio.Event().wait()

        asyncio.run(_run_webhook())
    else:
        # Long polling — local development
        logger.info("Bot started in polling mode")
        app.run_polling(
            allowed_updates=Update.ALL_TYPES,
            drop_pending_updates=True,
        )


if __name__ == "__main__":
    main()
