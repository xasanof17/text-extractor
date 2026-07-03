"""
EasyOCR engine wrapper.

Uses the model loaded by _worker_init in concurrency.py.
MUST only be called from inside ProcessPoolExecutor worker processes.
NO database imports.
"""

import logging
from typing import Tuple

logger = logging.getLogger(__name__)


def run_easyocr(image) -> Tuple[str, float]:
    """
    Run EasyOCR on a PIL image using the pre-loaded worker model.

    ⚠️ Must only be called from within a ProcessPoolExecutor worker process.
       The model is loaded once at worker init — calling this from the main
       process will raise RuntimeError.

    Args:
        image: PIL.Image.Image

    Returns:
        (text, mean_confidence) where confidence is 0-100
    """
    import numpy as np
    from bot.utils.concurrency import get_worker_easyocr_reader

    reader = get_worker_easyocr_reader()  # Raises RuntimeError if called outside worker

    try:
        img_np = np.array(image.convert("RGB"))
        results = reader.readtext(img_np, detail=1)

        if not results:
            return "", 0.0

        texts = []
        confidences = []
        for (_bbox, text, conf) in results:
            if text.strip():
                texts.append(text.strip())
                confidences.append(conf * 100.0)  # EasyOCR returns 0-1, normalize to 0-100

        combined_text = "\n".join(texts)
        mean_conf = float(sum(confidences) / len(confidences)) if confidences else 0.0

        logger.debug(f"EasyOCR: {len(combined_text)} chars, confidence={mean_conf:.1f}")
        return combined_text, mean_conf

    except Exception as e:
        logger.warning(f"EasyOCR failed: {e}")
        return "", 0.0
