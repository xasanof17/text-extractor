"""
ZIP extraction pipeline.

Receives an already-validated and extracted temp directory (zip_guard.py ran in
the main process). Detects MIME type per file, dispatches to the correct pipeline,
merges all results.

Runs inside ProcessPoolExecutor workers. NO database imports.
"""

import logging
import os
from pathlib import Path
from typing import Any, List, Optional

from bot.pipelines.base import ExtractionResult
from bot.extractors.text_extractor import clean_text
from bot.extractors.link_extractor import extract_links

logger = logging.getLogger(__name__)


def extract_zip(
    extract_dir: str,
    config: dict,
    job_id: str,
    shared_state: Any,
    depth: int = 0,
    user_language: Optional[str] = None,
) -> ExtractionResult:
    """
    Process all files inside an already-extracted ZIP directory.

    Args:
        extract_dir: Directory containing extracted files (zip_guard already validated)
        config: Worker config dict
        job_id: Job identifier for progress updates
        shared_state: multiprocessing.Manager().dict() proxy
        depth: Current recursion depth (for nested ZIPs)
        user_language: User's preferred language

    Returns:
        Merged ExtractionResult from all files
    """
    if depth > config.get("max_zip_depth", 3):
        return ExtractionResult(
            error=f"ZIP recursion depth limit exceeded ({depth} levels). Nested ZIPs skipped."
        )

    # Collect all files
    all_files: List[Path] = []
    for root, _dirs, files in os.walk(extract_dir):
        for fname in files:
            all_files.append(Path(root) / fname)

    if not all_files:
        return ExtractionResult(error="ZIP archive is empty.")

    total = len(all_files)
    merged_text_parts: List[str] = []
    merged_links: List[str] = []
    merged_tables: List[dict] = []
    merged_images: List[str] = []
    errors: List[str] = []
    total_confidence = 0.0
    engine_used = "parser"

    for file_index, file_path in enumerate(all_files):
        _update_progress(shared_state, job_id, file_index + 1, total)

        if _is_cancelled(shared_state, job_id):
            logger.info(f"ZIP extraction cancelled at file {file_index + 1}/{total}")
            break

        try:
            # Detect MIME type
            mime = _detect_mime(str(file_path))
            if mime is None:
                logger.debug(f"Skipping unsupported file: {file_path.name}")
                continue

            result = _dispatch(str(file_path), mime, config, job_id, shared_state, depth, user_language)

            if result.error:
                errors.append(f"{file_path.name}: {result.error}")
            else:
                if result.text:
                    merged_text_parts.append(f"[{file_path.name}]\n{result.text}")
                merged_links.extend(result.links or [])
                merged_tables.extend(result.tables or [])
                merged_images.extend(result.embedded_image_paths or [])
                total_confidence += result.confidence

        except Exception as e:
            errors.append(f"{file_path.name}: {str(e)}")
            logger.warning(f"ZIP file {file_path.name} failed: {e}")

    # Merge
    full_text = clean_text("\n\n".join(merged_text_parts))
    deduped_links = list(dict.fromkeys(merged_links + extract_links(full_text)))
    mean_confidence = total_confidence / max(len(all_files), 1)

    error_msg = None
    if errors and not merged_text_parts:
        error_msg = "All files in ZIP failed to process:\n" + "\n".join(errors[:5])
    elif errors:
        full_text += "\n\n[Warnings]\n" + "\n".join(errors[:5])

    from bot.utils.lang_detect import detect_language
    return ExtractionResult(
        text=full_text,
        links=deduped_links,
        tables=merged_tables,
        embedded_image_paths=merged_images,
        language=detect_language(full_text, user_language),
        confidence=round(mean_confidence, 1),
        engine_used=engine_used,
        page_count=len(all_files),
        file_type="application/zip",
        error=error_msg,
    )


def _dispatch(
    file_path: str,
    mime: str,
    config: dict,
    job_id: str,
    shared_state: Any,
    depth: int,
    user_language: Optional[str],
) -> ExtractionResult:
    """Route a file to the correct pipeline based on MIME type."""

    if mime.startswith("image/"):
        from bot.pipelines.image_pipeline import extract_image
        return extract_image(file_path, config, job_id, shared_state)

    if mime == "application/pdf":
        from bot.pipelines.pdf_pipeline import extract_pdf
        return extract_pdf(file_path, config, job_id, shared_state, user_language)

    if mime in ("application/zip", "application/x-zip-compressed"):
        # Nested ZIP — extract to sub-dir and recurse
        import tempfile
        from bot.security.zip_guard import validate_zip_file, safe_extract_zip
        try:
            validate_zip_file(file_path, config)
            sub_dir = Path(tempfile.mkdtemp(prefix="nested_zip_"))
            safe_extract_zip(file_path, sub_dir, config)
            return extract_zip(str(sub_dir), config, job_id, shared_state, depth + 1, user_language)
        except Exception as e:
            return ExtractionResult(error=f"Nested ZIP error: {str(e)}")

    if any(x in mime for x in ("wordprocessingml", "spreadsheetml", "presentationml", "msword", "ms-excel", "ms-powerpoint")):
        from bot.pipelines.office_pipeline import extract_office
        return extract_office(file_path, mime, config, job_id, shared_state, user_language)

    if mime in ("text/plain", "text/csv", "text/html", "application/csv"):
        from bot.pipelines.text_pipeline import extract_text_file
        return extract_text_file(file_path, mime, config, job_id, shared_state, user_language)

    return ExtractionResult(error=f"Unsupported file type in ZIP: {mime}")


def _detect_mime(file_path: str) -> Optional[str]:
    """Detect MIME type of a file using python-magic."""
    try:
        import magic
        mime = magic.from_file(file_path, mime=True)
        # Only process known types
        known_prefixes = ("image/", "text/", "application/pdf", "application/zip",
                          "application/vnd", "application/ms", "application/csv",
                          "application/x-zip")
        if any(mime.startswith(p) for p in known_prefixes):
            return mime
    except Exception:
        pass
    return None


def _update_progress(shared_state, job_id: str, page: int, total: int) -> None:
    try:
        if job_id in shared_state:
            state = dict(shared_state[job_id])
            state["page"] = page
            state["total"] = total
            shared_state[job_id] = state
    except Exception:
        pass


def _is_cancelled(shared_state, job_id: str) -> bool:
    try:
        return shared_state.get(job_id, {}).get("cancelled", False)
    except Exception:
        return False
