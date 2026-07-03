"""
OCR result merger — confidence-gated Tesseract-first, EasyOCR fallback.

Runs inside ProcessPoolExecutor workers. NO database imports.
"""

import logging
from typing import Tuple

from bot.ocr.preprocessor import preprocess_for_ocr
from bot.ocr.tesseract_engine import run_tesseract
from bot.ocr.easyocr_engine import run_easyocr

logger = logging.getLogger(__name__)


def run_ocr(image, config: dict) -> Tuple[str, float, str]:
    """
    Run OCR with confidence-gated fallback strategy:
      1. Preprocess image with OpenCV pipeline
      2. Run Tesseract (fast, low RAM)
      3. If Tesseract confidence >= threshold AND text non-empty → return Tesseract result
      4. Otherwise → run EasyOCR fallback (higher accuracy for difficult images)

    Args:
        image: PIL.Image.Image (raw, preprocessing applied inside)
        config: dict with 'ocr_confidence_threshold' key

    Returns:
        (text, confidence, engine_used) where engine_used is 'tesseract' or 'easyocr'
    """
    threshold = float(config.get("ocr_confidence_threshold", 65.0))

    # Preprocess
    try:
        processed = preprocess_for_ocr(image, config)
    except Exception as e:
        logger.warning(f"Preprocessing failed, using original image: {e}")
        processed = image

    # Try Tesseract first
    tess_text, tess_conf = run_tesseract(processed)

    if tess_text.strip() and tess_conf >= threshold:
        logger.debug(f"Using Tesseract result (conf={tess_conf:.1f} >= {threshold})")
        return tess_text, tess_conf, "tesseract"

    # Tesseract insufficient — try EasyOCR fallback
    logger.debug(
        f"Tesseract confidence {tess_conf:.1f} < {threshold} or empty text, "
        f"falling back to EasyOCR"
    )

    try:
        easy_text, easy_conf = run_easyocr(processed)

        # If EasyOCR also fails, return whichever had more text
        if not easy_text.strip() and tess_text.strip():
            return tess_text, tess_conf, "tesseract"

        if easy_text.strip():
            return easy_text, easy_conf, "easyocr"

    except RuntimeError as e:
        # EasyOCR not available in this worker (model failed to load)
        logger.warning(f"EasyOCR unavailable: {e}. Returning Tesseract result.")

    # Both failed — return whatever Tesseract got
    return tess_text, tess_conf, "tesseract"
