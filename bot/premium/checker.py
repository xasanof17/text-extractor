"""
Premium tier checker and limit enforcement.

All checks run in the MAIN PROCESS (DB calls).

Fix #1: Credits use atomic_decrement_credits() — no race conditions.
Fix #2: Burst limit applies to ALL tiers (not just free).
Tier precedence: lifetime → paid → credits → free
"""

import logging
from typing import Tuple

logger = logging.getLogger(__name__)


async def check_and_reserve(
    user: dict,
    file_size_bytes: int,
    config,
) -> Tuple[bool, str]:
    """
    Check whether a user may submit a file for processing.

    Performs:
      Step 0 — Burst check (Fix #2: ALL tiers have a burst limit)
      Step 1 — Tier precedence: lifetime → paid → credits → free
      Step 2 — File size check per tier

    For credits tier: atomically reserves one credit (Fix #1).

    Returns:
        (allowed: bool, reason: str)
        reason is empty string when allowed=True
    """
    from bot.db import queries

    telegram_id = user["telegram_id"]
    premium_type = user.get("premium_type", "free")

    # ── STEP 0: Burst check (ALL tiers) ─────────────────────────────────────
    # Fix #2: Burst limiting is not free-tier-only; prevents queue flooding
    burst_limits = {
        "lifetime": config.burst_lifetime_per_min,
        "paid": config.burst_paid_per_min,
        "trial": config.burst_paid_per_min,
        "credits": config.burst_paid_per_min,
        "free": config.burst_free_per_min,
    }
    burst_limit = burst_limits.get(premium_type, config.burst_free_per_min)
    recent = await queries.count_recent_burst(telegram_id, 60)

    if recent >= burst_limit:
        await queries.log_activity(telegram_id, "limit_hit", f"burst_exceeded tier={premium_type}", tier=premium_type)
        return False, (
            f"⏳ Too many requests. You've submitted {recent} file(s) in the last minute.\n"
            f"Your limit is {burst_limit}/min for your tier. Please wait a moment."
        )

    # Record this submission attempt for future burst checks
    await queries.record_burst_event(telegram_id)

    # ── STEP 1: Tier precedence ───────────────────────────────────────────────

    # 1a. LIFETIME — no daily limit, no expiry
    if premium_type == "lifetime":
        allowed, reason = await _check_file_size(file_size_bytes, config, is_premium=True)
        if allowed:
            await queries.log_activity(telegram_id, "file_processed", "tier=lifetime", tier="lifetime")
        return allowed, reason

    # 1b. PAID — check expiry, auto-revert if expired
    if premium_type == "paid":
        reverted = await queries.auto_revert_expired_premium(telegram_id)
        if reverted:
            # Fell through to free tier
            premium_type = "free"
        else:
            allowed, reason = await _check_file_size(file_size_bytes, config, is_premium=True)
            if allowed:
                await queries.log_activity(telegram_id, "file_processed", "tier=paid", tier="paid")
            return allowed, reason

    # 1c. CREDITS — atomic decrement (Fix #1)
    if premium_type == "credits":
        decremented = await queries.atomic_decrement_credits(telegram_id)
        if not decremented:
            await queries.log_activity(telegram_id, "limit_hit", "credits_exhausted", tier="credits")
            return False, (
                "💳 You've used all your credits.\n\n"
                "Contact the admin to purchase more credits with /redeem or ask for a top-up."
            )
        allowed, reason = await _check_file_size(file_size_bytes, config, is_premium=True)
        if not allowed:
            # Refund credit since we're rejecting the file
            await queries.refund_credit(telegram_id)
        else:
            await queries.log_activity(telegram_id, "file_processed", "tier=credits", tier="credits")
        return allowed, reason

    # 1d. FREE — daily limit + file size limit
    await queries.reset_daily_counts_if_needed(telegram_id)

    daily_count = user.get("daily_count", 0)
    # Re-fetch after potential reset
    from bot.db.database import get_db
    async with get_db().execute(
        "SELECT daily_count FROM users WHERE telegram_id = ?", (telegram_id,)
    ) as cursor:
        row = await cursor.fetchone()
        if row:
            daily_count = row[0]

    if daily_count >= config.daily_free_limit:
        await queries.log_activity(telegram_id, "limit_hit", f"daily_exceeded count={daily_count}", tier="free")
        return False, (
            f"📊 Daily limit reached ({daily_count}/{config.daily_free_limit} files).\n\n"
            f"Your limit resets at midnight UTC.\n"
            f"Use /redeem to upgrade to premium for more files."
        )

    # File size check for free tier
    allowed, reason = await _check_file_size(file_size_bytes, config, is_premium=False)
    if not allowed:
        return False, reason

    # Increment daily count
    await queries.increment_daily_count(telegram_id)
    await queries.log_activity(telegram_id, "file_processed", f"tier=free count={daily_count + 1}", tier="free")
    return True, ""


async def _check_file_size(
    file_size_bytes: int,
    config,
    is_premium: bool,
) -> Tuple[bool, str]:
    """Check file size against the appropriate tier limit."""
    if is_premium:
        max_mb = config.effective_max_premium_mb
    else:
        max_mb = config.max_free_mb

    max_bytes = max_mb * 1024 * 1024

    if file_size_bytes > max_bytes:
        size_mb = file_size_bytes / (1024 * 1024)
        if is_premium:
            note = f"\n\nℹ️ Telegram Bot API maximum is {config.effective_max_premium_mb}MB."
        else:
            note = (
                f"\n\nUpgrade to premium to process files up to "
                f"{config.effective_max_premium_mb}MB. Use /redeem to activate."
            )
        return False, (
            f"📦 File too large: {size_mb:.1f}MB (your limit: {max_mb}MB).{note}"
        )

    return True, ""
