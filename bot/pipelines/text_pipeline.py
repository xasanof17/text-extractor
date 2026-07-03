"""
Plain text and HTML extraction pipeline.

Handles:
- .txt: Direct UTF-8 read with latin-1 fallback
- .csv: Direct UTF-8 read with latin-1 fallback
- .html / .htm: BeautifulSoup text extraction + link extraction

⚠️ NO database imports. Runs inside ProcessPoolExecutor workers.
   Returns only picklable ExtractionResult.
"""

import logging
import os
from typing import Any, List

from bot.pipelines.base import ExtractionResult

logger = logging.getLogger(__name__)

# Supported MIME types for each mode
_TEXT_PLAIN_MIMES = {
    "text/plain",
    "text/csv",
    "application/csv",
}

_TEXT_HTML_MIMES = {
    "text/html",
    "application/xhtml+xml",
}


def _read_with_fallback(file_path: str) -> str:
    """
    Read a file as text using UTF-8, falling back to latin-1 on decode error.
    
    Args:
        file_path: Path to the text file
    
    Returns:
        File contents as string
    """
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            return f.read()
    except UnicodeDecodeError:
        logger.debug(f"UTF-8 decode failed for {file_path}, trying latin-1")
        with open(file_path, "r", encoding="latin-1") as f:
            return f.read()


def extract_text_file(
    file_path: str,
    mime_type: str,
    config_dict: dict,
    job_id: str,
    shared_state: Any,
) -> ExtractionResult:
    """
    Extract text and links from a plain text, CSV, or HTML file.
    
    Args:
        file_path: Path to the text/html file
        mime_type: MIME type to determine extraction strategy
        config_dict: Configuration dict
        job_id: Job identifier
        shared_state: Multiprocessing Manager dict proxy
    
    Returns:
        ExtractionResult with text and links
    """
    try:
        # Determine file type from both MIME and extension for robustness
        _, ext = os.path.splitext(file_path.lower())
        
        is_html = mime_type in _TEXT_HTML_MIMES or ext in (".html", ".htm")
        
        if is_html:
            return _extract_html(file_path, mime_type)
        else:
            return _extract_plain_text(file_path, mime_type)
    
    except Exception as e:
        logger.error(f"Text extraction failed for {file_path}: {e}", exc_info=True)
        return ExtractionResult(error=str(e))


def _extract_plain_text(file_path: str, mime_type: str) -> ExtractionResult:
    """
    Extract plain text from .txt or .csv files.
    
    Args:
        file_path: Path to the file
        mime_type: MIME type for metadata
    
    Returns:
        ExtractionResult with text content
    """
    text = _read_with_fallback(file_path)
    
    return ExtractionResult(
        text=text.strip(),
        links=[],
        tables=[],
        embedded_image_paths=[],
        engine_used="parser",
        file_type=mime_type,
    )


def _extract_html(file_path: str, mime_type: str) -> ExtractionResult:
    """
    Extract text and links from an HTML file using BeautifulSoup.
    
    Args:
        file_path: Path to the HTML file
        mime_type: MIME type for metadata
    
    Returns:
        ExtractionResult with text and hrefs
    """
    from bs4 import BeautifulSoup
    
    raw_html = _read_with_fallback(file_path)
    
    soup = BeautifulSoup(raw_html, features="lxml")
    
    # Remove script and style elements before text extraction
    for tag in soup(["script", "style", "head", "meta", "noscript"]):
        tag.decompose()
    
    # Extract clean text (get_text collapses whitespace)
    text = soup.get_text(separator="\n")
    
    # Clean up excessive blank lines
    lines = [line.strip() for line in text.splitlines()]
    cleaned_lines = []
    prev_blank = False
    for line in lines:
        if not line:
            if not prev_blank:
                cleaned_lines.append("")
            prev_blank = True
        else:
            cleaned_lines.append(line)
            prev_blank = False
    
    text = "\n".join(cleaned_lines).strip()
    
    # Extract hyperlinks
    links: List[str] = []
    seen_links: set = set()
    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"].strip()
        if href and href not in seen_links and not href.startswith("#"):
            seen_links.add(href)
            links.append(href)
    
    return ExtractionResult(
        text=text,
        links=links,
        tables=[],
        embedded_image_paths=[],
        engine_used="parser",
        file_type=mime_type,
    )
