"""
Configuration loader for Telegram Text Extractor Bot.

Loads all settings from environment variables (via .env file).
Raises ValueError with a clear message on any missing required key.
"""

import os
from dataclasses import dataclass, field
from typing import List, Optional
from dotenv import load_dotenv

# Load .env file (if present) before anything else reads env vars
load_dotenv()


def _require(key: str) -> str:
    """Get a required env var or raise ValueError with a helpful message."""
    value = os.getenv(key)
    if not value:
        raise ValueError(
            f"Missing required environment variable: {key}\n"
            f"Check your .env file — see .env.example for all required variables."
        )
    return value


def _optional(key: str, default: str) -> str:
    return os.getenv(key, default)


def _optional_int(key: str, default: int) -> int:
    raw = os.getenv(key)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ValueError(f"Environment variable {key} must be an integer, got: {raw!r}")


def _optional_float(key: str, default: float) -> float:
    raw = os.getenv(key)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        raise ValueError(f"Environment variable {key} must be a float, got: {raw!r}")


def _optional_bool(key: str, default: bool) -> bool:
    raw = os.getenv(key)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _parse_admin_ids(raw: str) -> List[int]:
    """Parse comma-separated admin IDs into a list of ints."""
    try:
        return [int(x.strip()) for x in raw.split(",") if x.strip()]
    except ValueError:
        raise ValueError(
            f"ADMIN_IDS must be a comma-separated list of integers, got: {raw!r}"
        )


@dataclass
class Config:
    # ── Bot ────────────────────────────────────────────────────────────────────
    bot_token: str
    admin_ids: List[int]

    # ── File limits ────────────────────────────────────────────────────────────
    max_free_mb: int            # Max file size for free users (MB)
    max_premium_mb: int         # Max file size for premium users (MB)
    max_decompressed_mb: int    # Zip bomb: max total uncompressed size (MB)
    max_zip_files: int          # Zip: max number of files inside archive
    max_zip_depth: int          # Zip: max recursion depth

    # ── Usage limits ───────────────────────────────────────────────────────────
    daily_free_limit: int       # Max files/day for free users
    burst_free_per_min: int     # Max files/min for free tier
    burst_paid_per_min: int     # Max files/min for paid/credits tier
    burst_lifetime_per_min: int # Max files/min for lifetime tier

    # ── OCR ────────────────────────────────────────────────────────────────────
    ocr_confidence_threshold: float  # 0-100; below this triggers EasyOCR fallback

    # ── Concurrency ────────────────────────────────────────────────────────────
    max_workers: int            # ProcessPoolExecutor worker count
    job_timeout_seconds: int    # Per-job timeout (seconds)

    # ── Deployment ─────────────────────────────────────────────────────────────
    webhook_mode: bool
    webhook_url: Optional[str]  # Required if webhook_mode=True
    webhook_port: int
    local_api_server_url: Optional[str]  # If set, unlocks > 20MB files

    # ── Storage & retention ────────────────────────────────────────────────────
    db_path: str
    history_expiry_days: int
    activity_log_expiry_days: int

    # ── Derived ────────────────────────────────────────────────────────────────
    effective_max_premium_mb: int = field(init=False)

    def __post_init__(self) -> None:
        # Telegram Bot API hard cap is 20MB without a local API server
        TELEGRAM_API_HARD_CAP_MB = 20
        if self.local_api_server_url:
            self.effective_max_premium_mb = self.max_premium_mb
        else:
            if self.max_premium_mb > TELEGRAM_API_HARD_CAP_MB:
                import logging
                logging.getLogger(__name__).warning(
                    f"MAX_PREMIUM_MB={self.max_premium_mb} exceeds Telegram Bot API hard cap "
                    f"of {TELEGRAM_API_HARD_CAP_MB}MB. Clamping to {TELEGRAM_API_HARD_CAP_MB}MB. "
                    f"Set LOCAL_API_SERVER_URL to unlock larger files."
                )
            self.effective_max_premium_mb = min(self.max_premium_mb, TELEGRAM_API_HARD_CAP_MB)

        if self.webhook_mode and not self.webhook_url:
            # Auto-detect Render.com external URL if not explicitly set
            render_url = os.getenv("RENDER_EXTERNAL_URL")
            if render_url:
                self.webhook_url = render_url.rstrip("/")
            else:
                raise ValueError(
                    "WEBHOOK_MODE=true requires WEBHOOK_URL to be set.\n"
                    "On Render this is auto-detected from RENDER_EXTERNAL_URL."
                )

    def to_worker_dict(self) -> dict:
        """
        Returns a plain serializable dict for passing to worker processes.
        Only includes values workers actually need — no tokens.
        """
        return {
            "ocr_confidence_threshold": self.ocr_confidence_threshold,
            "job_timeout_seconds": self.job_timeout_seconds,
            "max_decompressed_mb": self.max_decompressed_mb,
            "max_zip_files": self.max_zip_files,
            "max_zip_depth": self.max_zip_depth,
        }


def load_config() -> Config:
    """Load and validate all configuration from environment variables."""
    return Config(
        # Required
        bot_token=_require("BOT_TOKEN"),
        admin_ids=_parse_admin_ids(_require("ADMIN_IDS")),

        # File limits
        max_free_mb=_optional_int("MAX_FREE_MB", 10),
        max_premium_mb=_optional_int("MAX_PREMIUM_MB", 20),
        max_decompressed_mb=_optional_int("MAX_DECOMPRESSED_MB", 500),
        max_zip_files=_optional_int("MAX_ZIP_FILES", 100),
        max_zip_depth=_optional_int("MAX_ZIP_DEPTH", 3),

        # Usage limits
        daily_free_limit=_optional_int("DAILY_FREE_LIMIT", 10),
        burst_free_per_min=_optional_int("BURST_FREE_PER_MIN", 3),
        burst_paid_per_min=_optional_int("BURST_PAID_PER_MIN", 10),
        burst_lifetime_per_min=_optional_int("BURST_LIFETIME_PER_MIN", 20),

        # OCR
        ocr_confidence_threshold=_optional_float("OCR_CONFIDENCE_THRESHOLD", 65.0),

        # Concurrency
        max_workers=_optional_int("MAX_WORKERS", 2),
        job_timeout_seconds=_optional_int("JOB_TIMEOUT_SECONDS", 120),

        # Deployment
        webhook_mode=_optional_bool("WEBHOOK_MODE", False),
        webhook_url=os.getenv("WEBHOOK_URL"),
        webhook_port=_optional_int("WEBHOOK_PORT", 8080),
        local_api_server_url=os.getenv("LOCAL_API_SERVER_URL"),

        # Storage
        db_path=_optional("DB_PATH", "data/bot.db"),
        history_expiry_days=_optional_int("HISTORY_EXPIRY_DAYS", 30),
        activity_log_expiry_days=_optional_int("ACTIVITY_LOG_EXPIRY_DAYS", 90),
    )
