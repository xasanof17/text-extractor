"""
PDF extraction pipeline.

Handles native (text-based), scanned, and mixed PDFs.
Runs inside ProcessPoolExecutor workers. NO database imports.

Strategy per page:
  - Native page (has embedded text): extract text + links + images via PyMuPDF
  - Scanned page (image only): render at 300 DPI -> OCR via merger.py
  - All pages: pdfplumber for table detection
"""

import logging
import tempfile
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from bot.pipelines.base import ExtractionResult
from bot.extractors.text_extractor import clean_text
from bot.extractors.link_extractor import extract_links
from bot.extractors.table_extractor import format_table
from bot.utils.lang_detect import detect_language

logger = logging.getLogger(__name__)

# Threshold: if a page has fewer chars than this, treat as scanned
_NATIVE_TEXT_THRESHOLD = 20


def extract_pdf(
    file_path: str,
    config: dict,
    job_id: str,
    shared_state: Any,
    user_language: Optional[str] = None,
) -> ExtractionResult:
    """
    Extract structured data from a PDF file.

    Args:
        file_path: Path to the PDF file
        config: Worker config dict
        job_id: Unique job identifier
        shared_state: multiprocessing.Manager().dict() proxy
        user_language: User's preferred language (optional)

    Returns:
        ExtractionResult with text, links, tables, page_count, confidence
    """
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(file_path)
    except Exception as e:
        if "password" in str(e).lower() or "encrypted" in str(e).lower():
            return ExtractionResult(
                error="🔒 This PDF is password-protected. Please provide an unlocked version."
            )
        return ExtractionResult(error=f"Could not open PDF: {str(e)}")

    total_pages = len(doc)
    all_text_parts: List[str] = []
    all_links: List[str] = []
    all_tables: List[Dict] = []
    all_image_paths: List[str] = []
    total_confidence = 0.0
    ocr_page_count = 0
    engine_used = "native"
    temp_dir = tempfile.mkdtemp(prefix="pdf_imgs_")

    try:
        for page_num in range(total_pages):
            # Update progress
            _update_progress(shared_state, job_id, page_num + 1, total_pages)

            # Check cancel between pages
            if _is_cancelled(shared_state, job_id):
                logger.info(f"PDF extraction cancelled at page {page_num + 1}/{total_pages}")
                break

            page = doc[page_num]

            # ── Native text extraction ──────────────────────────────────────
            page_text = page.get_text("text")
            is_native = len(page_text.strip()) >= _NATIVE_TEXT_THRESHOLD

            if is_native:
                all_text_parts.append(page_text)

                # Extract hyperlinks from native page
                for link in page.get_links():
                    uri = link.get("uri", "")
                    if uri and uri.startswith(("http://", "https://", "ftp://")):
                        all_links.append(uri)

                # Extract embedded images from native page
                img_list = page.get_images(full=True)
                for img_index, img_ref in enumerate(img_list):
                    try:
                        xref = img_ref[0]
                        base_image = doc.extract_image(xref)
                        img_bytes = base_image["image"]
                        ext = base_image.get("ext", "png")
                        img_path = os.path.join(
                            temp_dir, f"page{page_num + 1}_img{img_index}.{ext}"
                        )
                        with open(img_path, "wb") as f:
                            f.write(img_bytes)
                        all_image_paths.append(img_path)
                    except Exception:
                        pass

            else:
                # ── Scanned page — render + OCR ─────────────────────────────
                try:
                    from PIL import Image
                    from bot.ocr.merger import run_ocr

                    # Render page at 300 DPI
                    mat = fitz.Matrix(300 / 72, 300 / 72)
                    pix = page.get_pixmap(matrix=mat, alpha=False)
                    img_bytes = pix.tobytes("png")

                    from io import BytesIO
                    pil_img = Image.open(BytesIO(img_bytes))

                    ocr_text, confidence, ocr_engine = run_ocr(pil_img, config)
                    if ocr_text.strip():
                        all_text_parts.append(ocr_text)
                        total_confidence += confidence
                        ocr_page_count += 1
                        engine_used = ocr_engine

                except Exception as e:
                    logger.warning(f"OCR failed on page {page_num + 1}: {e}")

            # ── Table extraction via pdfplumber (all pages) ──────────────────
            try:
                import pdfplumber
                with pdfplumber.open(file_path) as plumber_pdf:
                    if page_num < len(plumber_pdf.pages):
                        plumber_page = plumber_pdf.pages[page_num]
                        tables = plumber_page.extract_tables()
                        for table in (tables or []):
                            if table:
                                all_tables.append(format_table(table))
            except Exception as e:
                logger.debug(f"pdfplumber table extraction failed on page {page_num + 1}: {e}")

        doc.close()

    except Exception as e:
        try:
            doc.close()
        except Exception:
            pass
        logger.error(f"PDF pipeline error: {e}", exc_info=True)
        return ExtractionResult(error=f"PDF processing failed: {str(e)}")

    # Merge all text parts
    full_text = clean_text("\n\n".join(all_text_parts))

    # Merge links: from native pages + extracted from text
    text_links = extract_links(full_text)
    merged_links = list(dict.fromkeys(all_links + text_links))  # deduplicate, preserve order

    # Compute mean OCR confidence (native pages = 100%)
    native_pages = total_pages - ocr_page_count
    if total_pages > 0:
        mean_confidence = (native_pages * 100.0 + total_confidence) / total_pages
    else:
        mean_confidence = 100.0

    # If entirely native, engine is native
    if ocr_page_count == 0:
        engine_used = "native"

    language = detect_language(full_text, user_language)

    return ExtractionResult(
        text=full_text,
        links=merged_links,
        tables=all_tables,
        embedded_image_paths=all_image_paths,
        language=language,
        confidence=round(mean_confidence, 1),
        engine_used=engine_used,
        page_count=total_pages,
        file_type="application/pdf",
    )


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
