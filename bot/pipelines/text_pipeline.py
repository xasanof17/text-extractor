"""
Plain text file extraction pipeline: TXT, CSV, HTML.

Runs inside ProcessPoolExecutor workers. NO database imports.
"""

import logging
from typing import Any, Optional

from bot.pipelines.base import ExtractionResult
from bot.extractors.text_extractor import clean_text
from bot.extractors.link_extractor import extract_links
from bot.utils.lang_detect import detect_language

logger = logging.getLogger(__name__)


def extract_text_file(
    file_path: str,
    mime_type: str,
    config: dict,
    job_id: str,
    shared_state: Any,
    user_language: Optional[str] = None,
) -> ExtractionResult:
    """
    Extract text and links from plain text files.

    Supports: text/plain, text/csv, text/html, application/csv
    """
    _update_progress(shared_state, job_id, 0, 1)

    try:
        # Try UTF-8 first, fallback to latin-1
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                raw_text = f.read()
        except UnicodeDecodeError:
            with open(file_path, "r", encoding="latin-1") as f:
                raw_text = f.read()

        # HTML: extract text + links via BeautifulSoup
        if "html" in mime_type.lower():
            try:
                from bs4 import BeautifulSoup

                soup = BeautifulSoup(raw_text, "lxml")

                # Remove script and style tags
                for script_or_style in soup(["script", "style"]):
                    script_or_style.decompose()

                # Get text
                text = soup.get_text(separator="\n", strip=True)

                # Extract links from <a href="...">
                html_links = [a.get("href") for a in soup.find_all("a", href=True)]
                html_links = [
                    link for link in html_links
                    if link.startswith(("http://", "https://", "ftp://"))
                ]

                all_links = list(dict.fromkeys(html_links + extract_links(text)))
                clean_txt = clean_text(text)

                _update_progress(shared_state, job_id, 1, 1)

                return ExtractionResult(
                    text=clean_txt,
                    links=all_links,
                    language=detect_language(clean_txt, user_language),
                    confidence=100.0,
                    engine_used="parser",
                    page_count=1,
                    file_type=mime_type,
                )
            except Exception as e:
                logger.debug(f"HTML parsing failed, treating as plain text: {e}")

        # Plain text / CSV: just clean and extract links from text
        clean_txt = clean_text(raw_text)
        all_links = extract_links(clean_txt)

        _update_progress(shared_state, job_id, 1, 1)

        return ExtractionResult(
            text=clean_txt,
            links=all_links,
            language=detect_language(clean_txt, user_language),
            confidence=100.0,
            engine_used="parser",
            page_count=1,
            file_type=mime_type,
        )

    except Exception as e:
        logger.error(f"Text file extraction failed: {e}", exc_info=True)
        return ExtractionResult(error=f"Text file processing failed: {str(e)}")


def _update_progress(shared_state, job_id: str, page: int, total: int) -> None:
    try:
        if job_id in shared_state:
            state = dict(shared_state[job_id])
            state["page"] = page
            state["total"] = total
            shared_state[job_id] = state
    except Exception:
        pass
