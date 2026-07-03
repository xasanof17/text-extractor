"""
File exporters: generate .txt and .json output files from ExtractionResult.
"""

import json
from bot.pipelines.base import ExtractionResult


def generate_txt(result: ExtractionResult) -> str:
    """Generate a clean plain-text export of an ExtractionResult."""
    parts = []

    if result.error:
        return f"ERROR: {result.error}\n"

    parts.append("=" * 60)
    parts.append("EXTRACTED CONTENT")
    parts.append("=" * 60)

    if result.language and result.language != "unknown":
        parts.append(f"Language: {result.language.upper()}")
    if result.page_count and result.page_count > 1:
        parts.append(f"Pages: {result.page_count}")
    if result.engine_used:
        parts.append(f"Engine: {result.engine_used}")
    if result.confidence > 0:
        parts.append(f"Confidence: {result.confidence:.0f}%")
    parts.append("")

    if result.text:
        parts.append("--- TEXT ---")
        parts.append(result.text)
        parts.append("")

    if result.links:
        parts.append("--- LINKS ---")
        for i, url in enumerate(result.links, 1):
            parts.append(f"{i}. {url}")
        parts.append("")

    if result.tables:
        parts.append("--- TABLES ---")
        for i, table in enumerate(result.tables, 1):
            parts.append(f"\nTable {i}:")
            parts.append(table.get("markdown", ""))
        parts.append("")

    if result.embedded_image_paths:
        parts.append("--- EMBEDDED IMAGES ---")
        parts.append(f"{len(result.embedded_image_paths)} image(s) extracted from this file.")
        parts.append("")

    return "\n".join(parts)


def generate_json(result: ExtractionResult) -> str:
    """Generate a structured JSON export of an ExtractionResult."""
    data = result.to_dict()
    # Don't include temp image file paths in JSON export
    data.pop("embedded_image_paths", None)
    data.pop("file_hash", None)
    return json.dumps(data, ensure_ascii=False, indent=2)
