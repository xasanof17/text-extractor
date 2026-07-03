"""
Streaming message utility for Telegram.

Provides a live-typing effect like ChatGPT/Claude where the bot's response
is shown incrementally as it's being processed.

Uses message.edit_text() with smart throttling to avoid rate limits.
"""

import asyncio
import logging
import time
from typing import Optional

from telegram import Message
from telegram.error import RetryAfter, TimedOut, BadRequest

logger = logging.getLogger(__name__)


class StreamingMessage:
    """
    A message that updates incrementally with a typing effect.
    
    Usage:
        streaming = StreamingMessage(status_message)
        await streaming.start("Processing your file...")
        
        # Stream text incrementally
        for chunk in text_chunks:
            await streaming.append(chunk)
        
        await streaming.finalize()
    """
    
    def __init__(
        self,
        message: Message,
        min_update_interval: float = 2.0,  # Telegram rate limit: max ~30 edits/min per message
        max_length: int = 4096,
    ):
        """
        Args:
            message: The Telegram message object to edit
            min_update_interval: Minimum seconds between edits (default: 2s)
            max_length: Max message length (Telegram limit: 4096)
        """
        self.message = message
        self.min_update_interval = min_update_interval
        self.max_length = max_length
        
        self._buffer = ""
        self._last_update = 0.0
        self._is_streaming = False
        self._pending_edit = False
    
    async def start(self, initial_text: str = "⏳ Processing...") -> None:
        """Start streaming with an initial message."""
        self._buffer = initial_text
        self._is_streaming = True
        self._last_update = time.time()
        await self._edit_message(self._buffer)
    
    async def append(self, text: str, force: bool = False) -> None:
        """
        Append text to the streaming message.
        
        Args:
            text: Text chunk to append
            force: If True, force immediate update (ignore throttle)
        """
        if not self._is_streaming:
            return
        
        # Append to buffer
        self._buffer += text
        
        # Truncate if exceeds max length
        if len(self._buffer) > self.max_length:
            self._buffer = self._buffer[:self.max_length - 50] + "\n\n[truncated]"
            self._is_streaming = False  # Stop streaming when truncated
        
        # Update message if throttle window has passed
        now = time.time()
        elapsed = now - self._last_update
        
        if force or elapsed >= self.min_update_interval:
            await self._edit_message(self._buffer)
            self._last_update = now
        else:
            # Mark that we have pending content to flush
            self._pending_edit = True
    
    async def finalize(self) -> None:
        """Flush any pending content and finalize the message."""
        if self._pending_edit and self._is_streaming:
            await self._edit_message(self._buffer)
        self._is_streaming = False
        self._pending_edit = False
    
    async def replace(self, new_text: str) -> None:
        """Replace the entire message content (used for sectioned output)."""
        self._buffer = new_text
        await self._edit_message(self._buffer)
    
    async def _edit_message(self, text: str) -> None:
        """Edit the message with retry logic for Telegram rate limits."""
        if not text:
            return
        
        try:
            await self.message.edit_text(
                text,
                parse_mode="MarkdownV2",
                disable_web_page_preview=True,
            )
        except RetryAfter as e:
            # Hit rate limit — wait and retry
            logger.debug(f"Rate limited, waiting {e.retry_after}s")
            await asyncio.sleep(e.retry_after)
            try:
                await self.message.edit_text(text, parse_mode="MarkdownV2", disable_web_page_preview=True)
            except Exception:
                pass  # Give up after one retry
        except (TimedOut, BadRequest):
            # Message too old or parse error — try plain text
            try:
                await self.message.edit_text(text, disable_web_page_preview=True)
            except Exception:
                pass  # Give up silently
        except Exception as e:
            logger.debug(f"Message edit failed: {e}")


async def stream_extraction_result(
    streaming_msg: StreamingMessage,
    result,
    user_language: Optional[str] = None,
) -> None:
    """
    Stream an ExtractionResult with a typing effect.
    
    Shows sections incrementally:
    1. First shows "Extracting text..."
    2. Then streams the text chunk by chunk
    3. Then shows "Finding links..."
    4. Lists links incrementally
    5. Shows tables, images, metadata
    """
    from bot.formatter.telegram_formatter import _escape, _is_rtl_language
    
    if result.error:
        await streaming_msg.replace(f"❌ *Error*\n\n{_escape(result.error)}")
        return
    
    is_rtl = _is_rtl_language(result.language or user_language)
    rtl_mark = "\u200f" if is_rtl else ""
    
    # ── Step 1: Text extraction ───────────────────────────────────────────────
    if result.text:
        await streaming_msg.append("📄 *Extracting text...*\n\n", force=True)
        await asyncio.sleep(0.5)  # Brief pause for effect
        
        # Stream text in ~300 char chunks
        text = result.text
        chunk_size = 300
        for i in range(0, len(text), chunk_size):
            chunk = text[i:i + chunk_size]
            if i == 0:
                await streaming_msg.replace(f"📄 *Extracted Text*\n\n{rtl_mark}{_escape(chunk)}")
            else:
                await streaming_msg.append(_escape(chunk))
            await asyncio.sleep(0.1)  # Small delay between chunks
    
    # ── Step 2: Links ──────────────────────────────────────────────────────────
    if result.links:
        await asyncio.sleep(0.3)
        current = streaming_msg._buffer
        link_header = f"\n\n🔗 *Links*\n\n"
        await streaming_msg.replace(current + link_header + "_Scanning..._")
        await asyncio.sleep(0.5)
        
        link_lines = [f"{i + 1}\\. {_escape(url)}" for i, url in enumerate(result.links[:50])]
        if len(result.links) > 50:
            link_lines.append(f"_...and {len(result.links) - 50} more_")
        
        await streaming_msg.replace(current + link_header + "\n".join(link_lines))
    
    # ── Step 3: Tables ─────────────────────────────────────────────────────────
    if result.tables:
        await asyncio.sleep(0.3)
        current = streaming_msg._buffer
        for i, table in enumerate(result.tables[:10]):
            md = table.get("markdown", "")
            if md:
                header = f"\n\n📊 *Table {i + 1}*" if len(result.tables) > 1 else "\n\n📊 *Table*"
                await streaming_msg.replace(current + header + f"\n\n```\n{md[:1500]}\n```")
                current = streaming_msg._buffer
                await asyncio.sleep(0.3)
    
    # ── Step 4: Metadata ───────────────────────────────────────────────────────
    meta_parts = []
    if result.page_count and result.page_count > 1:
        meta_parts.append(f"📑 Pages: {result.page_count}")
    if result.language and result.language != "unknown":
        meta_parts.append(f"🌐 Language: {result.language.upper()}")
    if result.engine_used:
        engine_label = {
            "tesseract": "Tesseract OCR",
            "easyocr": "EasyOCR",
            "native": "Native PDF",
            "parser": "Document Parser"
        }.get(result.engine_used, result.engine_used)
        meta_parts.append(f"⚙️ Engine: {engine_label}")
    if result.confidence > 0 and result.engine_used not in ("native", "parser"):
        meta_parts.append(f"📊 Confidence: {result.confidence:.0f}%")
    
    if meta_parts:
        await asyncio.sleep(0.2)
        current = streaming_msg._buffer
        await streaming_msg.replace(current + "\n\nℹ️ *Metadata*\n\n" + "\n".join(meta_parts))
    
    await streaming_msg.finalize()
