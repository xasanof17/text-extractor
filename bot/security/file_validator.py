"""
File validation using magic bytes (not extension/MIME claims from the client).

All validation runs in the MAIN PROCESS before dispatching to workers.
"""

import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Allowed MIME types and their human-readable labels
ALLOWED_MIME_TYPES: dict[str, str] = {
    # Images
    "image/jpeg": "JPEG image",
    "image/png": "PNG image",
    "image/gif": "GIF image",
    "image/webp": "WebP image",
    "image/tiff": "TIFF image",
    "image/bmp": "BMP image",
    # PDF
    "application/pdf": "PDF document",
    # Office
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "Word document (DOCX)",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "Excel spreadsheet (XLSX)",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "PowerPoint (PPTX)",
    "application/msword": "Word document (DOC)",
    "application/vnd.ms-excel": "Excel spreadsheet (XLS)",
    "application/vnd.ms-powerpoint": "PowerPoint (PPT)",
    # Archives
    "application/zip": "ZIP archive",
    "application/x-zip-compressed": "ZIP archive",
    # Text
    "text/plain": "Text file",
    "text/csv": "CSV file",
    "text/html": "HTML file",
    "application/csv": "CSV file",
    # ODF
    "application/vnd.oasis.opendocument.text": "ODT document",
    "application/vnd.oasis.opendocument.spreadsheet": "ODS spreadsheet",
}


class SecurityError(Exception):
    """Raised when a file fails security validation."""
    pass


def validate_file_mime(file_path: str) -> str:
    """
    Validate a file's actual MIME type using magic bytes.
    
    Args:
        file_path: Path to the downloaded file
    
    Returns:
        The detected MIME type string
    
    Raises:
        SecurityError: If the MIME type is not in the allowed set
    """
    try:
        import magic
        detected_mime = magic.from_file(file_path, mime=True)
    except ImportError:
        # Fallback: use basic header inspection if python-magic not available
        logger.warning("python-magic not available, using basic MIME detection fallback")
        detected_mime = _fallback_mime_detect(file_path)

    logger.debug(f"File {file_path}: detected MIME = {detected_mime}")

    if detected_mime not in ALLOWED_MIME_TYPES:
        raise SecurityError(
            f"Unsupported file type: {detected_mime}. "
            f"Supported types: PDF, images (JPG/PNG/WEBP/TIFF), "
            f"Office files (DOCX/XLSX/PPTX), ZIP archives, TXT/CSV/HTML."
        )

    return detected_mime


def _fallback_mime_detect(file_path: str) -> str:
    """Basic magic-byte detection without python-magic library."""
    with open(file_path, "rb") as f:
        header = f.read(16)

    if header[:4] == b"%PDF":
        return "application/pdf"
    if header[:4] in (b"PK\x03\x04", b"PK\x05\x06"):
        return "application/zip"
    if header[:3] in (b"\xff\xd8\xff",):
        return "image/jpeg"
    if header[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if header[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"

    # Try reading as text
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            sample = f.read(512)
        if "<html" in sample.lower() or "<!doctype" in sample.lower():
            return "text/html"
        return "text/plain"
    except UnicodeDecodeError:
        return "application/octet-stream"


def check_file_size(file_size_bytes: int, max_mb: int) -> None:
    """
    Early rejection by file size before downloading.
    Uses Telegram's file_size field.
    
    Raises:
        SecurityError: If file exceeds the limit
    """
    max_bytes = max_mb * 1024 * 1024
    if file_size_bytes > max_bytes:
        size_mb = file_size_bytes / (1024 * 1024)
        raise SecurityError(
            f"File too large: {size_mb:.1f}MB (limit: {max_mb}MB). "
            f"Upgrade to premium for larger file support."
        )
