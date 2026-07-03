"""
Text cleaning and normalization.

Runs in both main process and worker processes. NO database imports.
"""

import re
import unicodedata


def clean_text(text: str) -> str:
    """
    Clean and normalize extracted text.

    - NFC Unicode normalization
    - Remove control characters (except newline, tab)
    - Deduplicate whitespace while preserving paragraph breaks
    - Preserve RTL markers for Arabic (\\u200f, \\u200e, \\u202b, \\u202c)
    """
    if not text:
        return ""

    # NFC normalization
    text = unicodedata.normalize("NFC", text)

    # Remove control characters except: \n (10), \t (9), RTL markers
    RTL_MARKERS = {"\u200f", "\u200e", "\u202b", "\u202c", "\u2067", "\u2066"}

    cleaned_chars = []
    for ch in text:
        if ch in RTL_MARKERS:
            cleaned_chars.append(ch)
        elif unicodedata.category(ch).startswith("C") and ch not in ("\n", "\t"):
            # Skip control chars
            continue
        else:
            cleaned_chars.append(ch)

    text = "".join(cleaned_chars)

    # Normalize line endings
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # Deduplicate multiple blank lines (keep at most 2 consecutive)
    text = re.sub(r"\n{3,}", "\n\n", text)

    # Deduplicate spaces within lines (but not newlines)
    lines = text.split("\n")
    lines = [re.sub(r" {2,}", " ", line) for line in lines]
    text = "\n".join(lines)

    return text.strip()
