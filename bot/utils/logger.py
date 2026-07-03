"""
Structured logging setup for Telegram Text Extractor Bot.

Sets up logging to both stdout and a rotating file.
"""

import logging
import logging.handlers
import sys
from pathlib import Path


def setup_logging(log_dir: str = "logs", log_level: int = logging.INFO) -> None:
    """
    Configure structured logging for the bot.
    
    Args:
        log_dir: Directory to write log files (will be created if missing)
        log_level: Logging level (default: INFO)
    """
    # Create log directory if it doesn't exist
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)

    # Format: timestamp | level | module | message
    log_format = "%(asctime)s | %(levelname)-8s | %(name)-30s | %(message)s"
    date_format = "%Y-%m-%d %H:%M:%S"
    
    formatter = logging.Formatter(log_format, date_format)

    # Root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)
    
    # Clear any existing handlers (e.g., from previous setup calls in tests)
    root_logger.handlers.clear()

    # Console handler (stdout)
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(log_level)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    # Rotating file handler (10MB per file, keep 5 backups)
    file_handler = logging.handlers.RotatingFileHandler(
        log_path / "bot.log",
        maxBytes=10 * 1024 * 1024,  # 10MB
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    # Suppress verbose third-party loggers
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.INFO)
    logging.getLogger("PIL").setLevel(logging.WARNING)

    root_logger.info("Logging initialized (console + rotating file)")


def get_logger(name: str) -> logging.Logger:
    """Get a logger instance for a specific module."""
    return logging.getLogger(name)


# ─────────────────────────────────────────────────────────────────────────────
# Debounced admin error alerter
# ─────────────────────────────────────────────────────────────────────────────

_admin_alert_times: dict = {}  # (error_type, msg_prefix) -> datetime


def make_error_handler(config):
    """
    Create a PTB error handler that DMs admins on unhandled exceptions.
    Debounced: max 1 alert per (error_type, message[:50]) per 5 minutes.
    """
    import traceback

    async def error_handler(update, context) -> None:
        from datetime import datetime

        error = context.error
        error_type = type(error).__name__
        error_msg = str(error)

        logger = logging.getLogger(__name__)
        logger.error(f"Unhandled exception: {error_type}: {error_msg}", exc_info=error)

        tb = "".join(traceback.format_exception(type(error), error, error.__traceback__))
        await _send_admin_alert(context.bot, config.admin_ids, error_type, tb[:1000])

    return error_handler


async def _send_admin_alert(bot, admin_ids: list, error_type: str, message: str) -> None:
    """Send a debounced error alert DM to all admins."""
    from datetime import datetime, timedelta

    key = (error_type, message[:50])
    now = datetime.utcnow()

    # Check debounce: suppress if same error within 5 minutes
    if key in _admin_alert_times:
        elapsed = now - _admin_alert_times[key]
        if elapsed < timedelta(seconds=300):
            return  # Suppressed

    _admin_alert_times[key] = now

    alert_text = (
        f"🚨 *Bot Error*\n\n"
        f"Type: `{error_type}`\n\n"
        f"```\n{message[:800]}\n```"
    )

    for admin_id in admin_ids:
        try:
            await bot.send_message(admin_id, alert_text, parse_mode="MarkdownV2")
        except Exception:
            pass  # Don't let alert failures cause more alerts
