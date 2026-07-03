"""
URL/link extraction from text.

Runs in both main process (formatter) and worker processes (pipelines).
NO database imports.
"""

import re
from typing import List
from urllib.parse import urlparse


# Regex pattern for URLs (http/https/ftp)
_URL_PATTERN = re.compile(
    r'http[s]?://(?:[a-zA-Z]|[0-9]|[$-_@.&+]|[!*\\(\\),]|(?:%[0-9a-fA-F][0-9a-fA-F]))+'
)


def extract_links(text: str) -> List[str]:
    """
    Extract all valid HTTP/HTTPS/FTP URLs from text.

    Args:
        text: Raw text that may contain URLs

    Returns:
        Deduplicated, sorted list of valid URLs
    """
    if not text:
        return []

    # Find all URL candidates
    candidates = _URL_PATTERN.findall(text)

    # Validate and deduplicate
    valid_urls = []
    seen = set()

    for url in candidates:
        # Clean up trailing punctuation (common in natural text)
        url = url.rstrip(".,;:!?)'\"")

        if url in seen:
            continue

        # Validate using urlparse
        try:
            parsed = urlparse(url)
            if parsed.scheme in ("http", "https", "ftp") and parsed.netloc:
                valid_urls.append(url)
                seen.add(url)
        except Exception:
            pass

    return sorted(valid_urls)
