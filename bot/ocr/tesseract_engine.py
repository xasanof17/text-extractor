"""
Tesseract OCR engine wrapper.

Runs inside ProcessPoolExecutor workers. NO database imports.
Returns (text, mean_confidence) for use by merger.py.
"""

import logging
from typing import Tuple

logger = logging.getLogger(__name__)

# Tesseract config for best accuracy on mixed Arabic/English documents
_TESS_CONFIG = "--oem 3 --psm 6"
_LANGUAGES = "ara+eng"


def run_tesseract(image, languages: str = _LANGUAGES) -> Tuple[str, float]:
    """
    Run Tesseract OCR on a preprocessed PIL image.

    Args:
        image: PIL.Image.Image (should be preprocessed grayscale)
        languages: Tesseract language string, e.g. "ara+eng"

    Returns:
        (text, mean_confidence) where confidence is 0-100
    """
    import pytesseract

    try:
        # Get per-word confidence data
        data = pytesseract.image_to_data(
            image,
            lang=languages,
            config=_TESS_CONFIG,
            output_type=pytesseract.Output.DICT,
        )

        # Compute mean confidence from non-empty words with valid confidence
        confidences = [
            int(c) for c, txt in zip(data["conf"], data["text"])
            if txt.strip() and str(c).lstrip("-").isdigit() and int(c) >= 0
        ]
        mean_conf = float(sum(confidences) / len(confidences)) if confidences else 0.0

        # Get clean text
        text = pytesseract.image_to_string(
            image,
            lang=languages,
            config=_TESS_CONFIG,
        ).strip()

        logger.debug(f"Tesseract: {len(text)} chars, confidence={mean_conf:.1f}")
        return text, mean_conf

    except Exception as e:
        logger.warning(f"Tesseract failed: {e}")
        return "", 0.0
