"""
Premium tier management: code generation, granting/revoking premium, credits.

All functions run in the MAIN PROCESS.
Codes are stored hashed (SHA-256) — plaintext is never stored after generation.
"""

import hashlib
import logging
import secrets
from typing import List

logger = logging.getLogger(__name__)


def hash_code(plaintext_code: str) -> str:
    """Hash a premium code for safe storage (SHA-256 hex digest)."""
    return hashlib.sha256(plaintext_code.encode("utf-8")).hexdigest()


async def generate_codes(n: int, admin_id: int) -> List[str]:
    """
    Generate N cryptographically random premium access codes.

    Stores the SHA-256 hash of each code in the database.
    Returns the plaintext codes (shown to admin only, never stored again).

    Args:
        n: Number of codes to generate
        admin_id: Telegram ID of the admin generating codes

    Returns:
        List of plaintext code strings
    """
    from bot.db.queries import save_premium_code, log_admin_action

    codes = []
    for _ in range(n):
        plaintext = secrets.token_urlsafe(16)  # ~128-bit entropy
        code_hash = hash_code(plaintext)
        await save_premium_code(code_hash, admin_id)
        codes.append(plaintext)

    await log_admin_action(admin_id, "gencode", detail=f"generated {n} codes")
    logger.info(f"Admin {admin_id} generated {n} premium codes")
    return codes


async def redeem_code(plaintext_code: str, user_id: int) -> bool:
    """
    Attempt to redeem a premium access code.

    Returns True if successful, False if invalid or already used.
    """
    from bot.db.queries import redeem_premium_code, log_activity

    code_hash = hash_code(plaintext_code)
    success = await redeem_premium_code(code_hash, user_id)

    if success:
        await log_activity(user_id, "code_redeemed", "30-day paid premium granted")
        logger.info(f"User {user_id} redeemed a premium code")
    else:
        await log_activity(user_id, "code_redeemed", "failed: invalid or already used")

    return success


async def grant_lifetime_premium(telegram_id: int, admin_id: int) -> None:
    """Admin-granted lifetime premium."""
    from bot.db.queries import grant_lifetime, log_activity, log_admin_action
    await grant_lifetime(telegram_id)
    await log_activity(telegram_id, "premium_granted", "lifetime premium granted by admin")
    await log_admin_action(admin_id, "grantlifetime", target_user_id=telegram_id)
    logger.info(f"Lifetime premium granted to user {telegram_id} by admin {admin_id}")


async def revoke_user_premium(telegram_id: int, admin_id: int) -> None:
    """Revoke premium and revert user to free tier."""
    from bot.db.queries import revoke_premium, log_activity, log_admin_action
    await revoke_premium(telegram_id)
    await log_activity(telegram_id, "admin_action", "premium revoked by admin")
    await log_admin_action(admin_id, "revokepremium", target_user_id=telegram_id)
    logger.info(f"Premium revoked for user {telegram_id} by admin {admin_id}")


async def add_user_credits(telegram_id: int, amount: int, admin_id: int) -> None:
    """Add credits to a user's balance (additive, not set)."""
    from bot.db.queries import add_credits, log_activity, log_admin_action
    await add_credits(telegram_id, amount)
    await log_activity(telegram_id, "credits_added", f"{amount} credits added by admin")
    await log_admin_action(admin_id, "addcredits", target_user_id=telegram_id, detail=f"+{amount}")
    logger.info(f"{amount} credits added to user {telegram_id} by admin {admin_id}")


async def set_user_premium_type(telegram_id: int, ptype: str, admin_id: int) -> None:
    """Directly set a user's premium_type."""
    from bot.db.database import get_db
    from bot.db.queries import log_activity, log_admin_action

    valid_types = ("free", "trial", "paid", "lifetime", "credits")
    if ptype not in valid_types:
        raise ValueError(f"Invalid premium_type: {ptype!r}. Valid: {valid_types}")

    db = get_db()
    await db.execute(
        "UPDATE users SET premium_type = ? WHERE telegram_id = ?",
        (ptype, telegram_id),
    )
    await db.commit()
    await log_activity(telegram_id, "admin_action", f"premium_type set to {ptype} by admin")
    await log_admin_action(admin_id, "setpremiumtype", target_user_id=telegram_id, detail=ptype)
