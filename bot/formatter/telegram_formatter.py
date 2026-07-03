"""
Telegram message formatter.

Converts ExtractionResult into one or more Telegram messages (≤4096 chars each),
with sectioned output, RTL support, and confidence warnings.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from bot.pipelines.base import ExtractionResult

logger = logging.getLogger(__name__)

# Telegram's hard message length limit
_MAX_MSG_LEN = 4096

# Confidence below this triggers a warning to the user
_LOW_CONFIDENCE_THRESHOLD = 65.0


def format_result(
    result: ExtractionResult,
    user_language: Optional[str] = None,
    confidence_threshold: float = _LOW_CONFIDENCE_THRESHOLD,
) -> List[str]:
    """
    Format an ExtractionResult into a list of Telegram messages.

    Each message is ≤4096 chars. Long sections are split on word boundaries.

    Args:
        result: The extraction result to format
        user_language: User's language preference (for RTL detection)
        confidence_threshold: Below this, prepend a low-confidence warning

    Returns:
        List of formatted message strings (send each as a separate message)
    """
    if result.error:
        return [f"❌ *Error*\n\n{_escape(result.error)}"]

    sections: List[str] = []
    is_rtl = _is_rtl_language(result.language or user_language)
    rtl_mark = "\u200f" if is_rtl else ""

    # ── Confidence warning ────────────────────────────────────────────────────
    if result.confidence > 0 and result.confidence < confidence_threshold:
        sections.append(
            f"⚠️ *Low confidence OCR result* ({result.confidence:.0f}%) — "
            f"please review the text carefully."
        )

    # ── Text section ──────────────────────────────────────────────────────────
    if result.text:
        text_content = f"{rtl_mark}{_escape(result.text)}"
        text_section = f"📄 *Extracted Text*\n\n{text_content}"
        sections.append(text_section)

    # ── Links section ─────────────────────────────────────────────────────────
    if result.links:
        link_lines = [f"{i + 1}\\. {_escape(url)}" for i, url in enumerate(result.links[:50])]
        if len(result.links) > 50:
            link_lines.append(f"_...and {len(result.links) - 50} more_")
        sections.append("🔗 *Links*\n\n" + "\n".join(link_lines))

    # ── Tables section ────────────────────────────────────────────────────────
    if result.tables:
        for i, table in enumerate(result.tables[:10]):
            md = table.get("markdown", "")
            if md:
                header = f"📊 *Table {i + 1}*" if len(result.tables) > 1 else "📊 *Table*"
                sections.append(f"{header}\n\n```\n{md[:1500]}\n```")

    # ── Embedded images section ───────────────────────────────────────────────
    if result.embedded_image_paths:
        count = len(result.embedded_image_paths)
        sections.append(
            f"🖼 *Embedded Images*\n\n{count} image(s) found in this file."
        )

    # ── Metadata footer ───────────────────────────────────────────────────────
    meta_parts = []
    if result.page_count and result.page_count > 1:
        meta_parts.append(f"📑 Pages: {result.page_count}")
    if result.language and result.language != "unknown":
        meta_parts.append(f"🌐 Language: {result.language.upper()}")
    if result.engine_used:
        engine_label = {"tesseract": "Tesseract OCR", "easyocr": "EasyOCR", "native": "Native PDF", "parser": "Document Parser"}.get(result.engine_used, result.engine_used)
        meta_parts.append(f"⚙️ Engine: {engine_label}")
    if result.confidence > 0 and result.engine_used not in ("native", "parser"):
        meta_parts.append(f"📊 Confidence: {result.confidence:.0f}%")

    if meta_parts:
        sections.append("ℹ️ *Metadata*\n\n" + "\n".join(meta_parts))

    if not sections:
        return ["ℹ️ No extractable content found in this file."]

    # ── Split into ≤4096 char messages ────────────────────────────────────────
    return _split_into_messages(sections)


def _split_into_messages(sections: List[str]) -> List[str]:
    """
    Pack sections into messages, never exceeding _MAX_MSG_LEN per message.
    If a single section exceeds the limit, split it on word boundaries.
    """
    messages: List[str] = []
    current_parts: List[str] = []
    current_len = 0

    for section in sections:
        # If section itself exceeds limit, split it
        if len(section) > _MAX_MSG_LEN:
            # First flush current
            if current_parts:
                messages.append("\n\n".join(current_parts))
                current_parts = []
                current_len = 0
            # Split the large section
            for chunk in _split_text(section, _MAX_MSG_LEN):
                messages.append(chunk)
            continue

        separator_len = 2 if current_parts else 0  # "\n\n" separator
        if current_len + separator_len + len(section) > _MAX_MSG_LEN:
            if current_parts:
                messages.append("\n\n".join(current_parts))
            current_parts = [section]
            current_len = len(section)
        else:
            current_parts.append(section)
            current_len += separator_len + len(section)

    if current_parts:
        messages.append("\n\n".join(current_parts))

    return messages or ["ℹ️ No content extracted."]


def _split_text(text: str, max_len: int) -> List[str]:
    """Split a long text into chunks ≤ max_len, breaking on word boundaries."""
    if len(text) <= max_len:
        return [text]

    chunks = []
    while text:
        if len(text) <= max_len:
            chunks.append(text)
            break
        # Find last space before max_len
        split_at = text.rfind(" ", 0, max_len)
        if split_at == -1:
            split_at = max_len  # No space found, hard cut
        chunks.append(text[:split_at])
        text = text[split_at:].lstrip()

    return chunks


def _is_rtl_language(language: Optional[str]) -> bool:
    """Returns True for right-to-left languages."""
    RTL_LANGS = {"ar", "he", "fa", "ur", "yi", "arc", "prs", "ckb"}
    if not language:
        return False
    return language.lower()[:2] in RTL_LANGS


def _escape(text: str) -> str:
    """Escape MarkdownV2 special characters."""
    # Only escape characters that cause parse errors in Telegram MarkdownV2
    # when not inside a code block
    special = r"_[]()~`>#+=|{}.!"
    result = []
    for ch in text:
        if ch in special:
            result.append(f"\\{ch}")
        else:
            result.append(ch)
    return "".join(result)
