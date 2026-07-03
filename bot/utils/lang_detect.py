"""
Language detection with user preference override.

Runs in both main process and worker processes. NO database imports.
"""

import logging
from typing import Optional

logger = logging.getLogger(__name__)


def detect_language(text: str, user_preference: Optional[str] = None) -> str:
    """
    Detect the language of extracted text using langdetect.

    Args:
        text: Text to analyze (uses first 500 chars)
        user_preference: User's preferred language setting from DB
                         If set to anything other than "auto", returns this instead

    Returns:
        ISO 639-1 language code (e.g. "en", "ar", "fr") or "unknown"
    """
    # User override
    if user_preference and user_preference != "auto":
        return user_preference

    if not text or len(text.strip()) < 10:
        return "unknown"

    try:
        from langdetect import detect
        sample = text[:500]
        lang = detect(sample)
        return lang
    except Exception as e:
        logger.debug(f"Language detection failed: {e}")
        return "unknown"
