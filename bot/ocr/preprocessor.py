"""
Image preprocessing pipeline for OCR accuracy improvement.

Runs inside ProcessPoolExecutor workers. NO database imports.
"""

import logging
import math
import numpy as np

logger = logging.getLogger(__name__)


def preprocess_for_ocr(image, config: dict = None) -> "PIL.Image.Image":
    """
    Apply a sequence of preprocessing steps to improve OCR accuracy.

    Steps (each individually skippable via config flags):
      1. Grayscale conversion
      2. Denoising (fastNlMeansDenoising)
      3. Deskew (Hough transform angle correction)
      4. CLAHE contrast enhancement
      5. Adaptive threshold binarization

    Args:
        image: PIL.Image.Image
        config: optional dict with boolean keys to skip steps:
                skip_denoise, skip_deskew, skip_clahe, skip_threshold

    Returns:
        Processed PIL.Image.Image (grayscale)
    """
    import cv2
    from PIL import Image

    cfg = config or {}

    # Convert PIL -> numpy BGR
    img_np = np.array(image.convert("RGB"))
    img_bgr = cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR)

    # 1. Grayscale
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)

    # 2. Denoise
    if not cfg.get("skip_denoise", False):
        try:
            gray = cv2.fastNlMeansDenoising(gray, h=10, templateWindowSize=7, searchWindowSize=21)
        except Exception as e:
            logger.debug(f"Denoising skipped: {e}")

    # 3. Deskew
    if not cfg.get("skip_deskew", False):
        try:
            gray = _deskew(gray)
        except Exception as e:
            logger.debug(f"Deskew skipped: {e}")

    # 4. CLAHE contrast enhancement
    if not cfg.get("skip_clahe", False):
        try:
            clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
            gray = clahe.apply(gray)
        except Exception as e:
            logger.debug(f"CLAHE skipped: {e}")

    # 5. Adaptive threshold binarization
    if not cfg.get("skip_threshold", False):
        try:
            gray = cv2.adaptiveThreshold(
                gray, 255,
                cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                cv2.THRESH_BINARY,
                blockSize=11,
                C=2,
            )
        except Exception as e:
            logger.debug(f"Threshold skipped: {e}")

    return Image.fromarray(gray)


def _deskew(gray_np: np.ndarray) -> np.ndarray:
    """
    Detect and correct image skew using Hough line transform.
    Returns the rotated image.
    """
    import cv2

    # Detect edges
    edges = cv2.Canny(gray_np, 50, 150, apertureSize=3)

    # Hough line detection
    lines = cv2.HoughLines(edges, 1, math.pi / 180, threshold=100)
    if lines is None:
        return gray_np

    # Compute dominant angle
    angles = []
    for line in lines[:min(len(lines), 50)]:  # Use up to 50 lines
        rho, theta = line[0]
        angle = math.degrees(theta) - 90
        if -45 <= angle <= 45:
            angles.append(angle)

    if not angles:
        return gray_np

    median_angle = float(np.median(angles))
    if abs(median_angle) < 0.5:
        # Negligible skew — skip rotation to avoid quality loss
        return gray_np

    # Rotate to correct skew
    h, w = gray_np.shape
    center = (w // 2, h // 2)
    M = cv2.getRotationMatrix2D(center, median_angle, 1.0)
    rotated = cv2.warpAffine(
        gray_np, M, (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return rotated
