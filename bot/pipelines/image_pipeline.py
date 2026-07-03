"""
Image extraction pipeline.

Handles JPEG, PNG, WebP, TIFF, BMP and any other image format supported by Pillow.
Runs inside ProcessPoolExecutor workers. NO database imports.
"""

import logging

from bot.pipelines.base import ExtractionResult, Pipeline
from bot.ocr.merger import run_ocr
from bot.extractors.link_extractor import extract_links

logger = logging.getLogger(__name__)


def extract_image(file_path: str, config: dict, job_id: str, shared_state) -> ExtractionResult:
    """
    Extract text (and links) from an image file using OCR.

    Args:
        file_path: Path to the image file
        config: Worker config dict
        job_id: Unique job identifier for shared_state updates
        shared_state: multiprocessing.Manager().dict() proxy

    Returns:
        ExtractionResult with text, links, language, confidence, engine_used
    """
    try:
        from PIL import Image
        from bot.utils.lang_detect import detect_language

        # Update progress
        _update_progress(shared_state, job_id, 0, 1)

        # Check cancel
        if _is_cancelled(shared_state, job_id):
            return ExtractionResult(error="Job cancelled by user.")

        # Load image
        image = Image.open(file_path)
        image.load()  # Force-load to catch corrupt files early

        # Run OCR
        text, confidence, engine_used = run_ocr(image, config)

        # Extract links from text
        links = extract_links(text)

        # Detect language
        language = detect_language(text)

        _update_progress(shared_state, job_id, 1, 1)

        return ExtractionResult(
            text=text,
            links=links,
            tables=[],
            language=language,
            confidence=confidence,
            engine_used=engine_used,
            page_count=1,
            file_type="image",
        )

    except Exception as e:
        logger.error(f"Image pipeline error: {e}", exc_info=True)
        return ExtractionResult(error=f"Image processing failed: {str(e)}")


def _update_progress(shared_state, job_id: str, page: int, total: int) -> None:
    """Safely update shared_state progress."""
    try:
        if job_id in shared_state:
            state = dict(shared_state[job_id])
            state["page"] = page
            state["total"] = total
            shared_state[job_id] = state
    except Exception:
        pass


def _is_cancelled(shared_state, job_id: str) -> bool:
    """Check if the cancel flag is set for this job."""
    try:
        return shared_state.get(job_id, {}).get("cancelled", False)
    except Exception:
        return False
