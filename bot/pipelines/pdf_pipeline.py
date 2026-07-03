"""
PDF extraction pipeline.

Handles two classes of PDF pages:
- Native (has selectable text): extract text, hyperlinks, and embedded images via PyMuPDF
- Scanned (image-only): render at 300 DPI → preprocess → OCR via merger

All pages also run through pdfplumber for table detection (works for both types).

⚠️ NO database imports. This module runs inside a ProcessPoolExecutor worker.
   Returns only picklable ExtractionResult.
"""

import io
import logging
import os
import tempfile
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image

from bot.pipelines.base import ExtractionResult
from bot.ocr.merger import merge_ocr_results

logger = logging.getLogger(__name__)

# Minimum number of characters on a page to consider it "native" (not scanned)
_NATIVE_TEXT_MIN_CHARS = 20
# DPI for rendering scanned pages
_RENDER_DPI = 300


def _is_native_page(page) -> bool:
    """
    Detect if a fitz page contains selectable text (native) or is image-only (scanned).
    
    A page is considered native if it has at least _NATIVE_TEXT_MIN_CHARS characters
    of extractable text.
    """
    text = page.get_text("text").strip()
    return len(text) >= _NATIVE_TEXT_MIN_CHARS


def _extract_native_page(
    page,
    page_index: int,
    doc,
    embed_dir: str,
) -> Tuple[str, List[str], List[str]]:
    """
    Extract text, hyperlinks, and embedded images from a native (text-based) PDF page.
    
    Args:
        page: fitz page object
        page_index: 0-based page index
        doc: fitz document object (for image extraction)
        embed_dir: directory to save embedded images
    
    Returns:
        (text, links, image_paths)
    """
    # Text extraction
    text = page.get_text("text").strip()
    
    # Hyperlink extraction
    links = []
    for link in page.get_links():
        if link.get("kind") == 2:  # External URI
            uri = link.get("uri", "").strip()
            if uri:
                links.append(uri)
    
    # Embedded image extraction
    image_paths = []
    image_list = page.get_images(full=True)
    
    for img_index, img_info in enumerate(image_list):
        xref = img_info[0]
        try:
            base_image = doc.extract_image(xref)
            image_bytes = base_image.get("image", b"")
            image_ext = base_image.get("ext", "png")
            
            if not image_bytes:
                continue
            
            img_filename = f"page{page_index + 1}_img{img_index + 1}.{image_ext}"
            img_path = os.path.join(embed_dir, img_filename)
            
            with open(img_path, "wb") as f:
                f.write(image_bytes)
            
            image_paths.append(img_path)
        except Exception as e:
            logger.debug(f"Failed to extract image {img_index} from page {page_index}: {e}")
    
    return text, links, image_paths


def _render_page_to_pil(page, dpi: int = _RENDER_DPI) -> Image.Image:
    """
    Render a fitz page to a PIL Image at the specified DPI.
    
    Args:
        page: fitz page object
        dpi: Resolution in dots per inch
    
    Returns:
        PIL Image
    """
    zoom = dpi / 72.0  # fitz default is 72 DPI
    matrix = __import__("fitz").Matrix(zoom, zoom)
    pixmap = page.get_pixmap(matrix=matrix, alpha=False)
    
    # Convert fitz pixmap to PIL Image
    img_bytes = pixmap.tobytes("png")
    return Image.open(io.BytesIO(img_bytes)).convert("RGB")


def _extract_tables_pdfplumber(file_path: str, page_number: int) -> List[Dict[str, Any]]:
    """
    Extract tables from a single PDF page using pdfplumber.
    
    Args:
        file_path: Path to the PDF file
        page_number: 0-based page index
    
    Returns:
        List of table dicts with "markdown" and "json" keys
    """
    tables = []
    try:
        import pdfplumber
        with pdfplumber.open(file_path) as plumb_pdf:
            if page_number >= len(plumb_pdf.pages):
                return []
            
            plumb_page = plumb_pdf.pages[page_number]
            raw_tables = plumb_page.extract_tables()
            
            for raw_table in (raw_tables or []):
                if not raw_table:
                    continue
                
                # Build JSON representation (list of row lists)
                json_table = [
                    [str(cell) if cell is not None else "" for cell in row]
                    for row in raw_table
                ]
                
                # Build Markdown representation
                md_lines = []
                if json_table:
                    # Header row
                    md_lines.append("| " + " | ".join(json_table[0]) + " |")
                    # Separator
                    md_lines.append("|" + "|".join(["---"] * len(json_table[0])) + "|")
                    # Data rows
                    for row in json_table[1:]:
                        md_lines.append("| " + " | ".join(row) + " |")
                
                tables.append({
                    "markdown": "\n".join(md_lines),
                    "json": json_table,
                })
    
    except Exception as e:
        logger.debug(f"pdfplumber table extraction failed for page {page_number}: {e}")
    
    return tables


def extract_pdf(
    file_path: str,
    config_dict: dict,
    job_id: str,
    shared_state: Any,
) -> ExtractionResult:
    """
    Extract all content from a PDF file.
    
    For each page:
    - Detects native vs scanned pages using PyMuPDF text extraction
    - Native pages: text + hyperlinks + embedded images via fitz
    - Scanned pages: render at 300 DPI → OCR merger
    - All pages: run pdfplumber for table detection
    
    Progress is written to shared_state[job_id] between each page.
    Cancel checks happen between each page.
    
    Args:
        file_path: Path to the PDF file
        config_dict: Configuration dict
        job_id: Job identifier for progress tracking
        shared_state: Multiprocessing Manager dict proxy
    
    Returns:
        ExtractionResult (always picklable, never raises)
    """
    import fitz  # PyMuPDF
    
    embed_dir = tempfile.mkdtemp(prefix="pdf_images_")
    
    try:
        doc = fitz.open(file_path)
    except Exception as e:
        return ExtractionResult(error=str(e))
    
    try:
        # Handle password-protected PDFs
        if doc.is_encrypted:
            doc.close()
            return ExtractionResult(error="This PDF is password-protected.")
        
        total_pages = len(doc)
        
        all_text_parts: List[str] = []
        all_links: List[str] = []
        all_tables: List[Dict[str, Any]] = []
        all_image_paths: List[str] = []
        
        # Track OCR confidence for scanned pages
        ocr_confidences: List[float] = []
        engines_used: List[str] = []
        
        # Initialize progress
        try:
            state = dict(shared_state.get(job_id, {}))
            state.update({"page": 0, "total": total_pages, "cancelled": state.get("cancelled", False)})
            shared_state[job_id] = state
        except Exception:
            pass
        
        for page_index in range(total_pages):
            # --- Cancel check ---
            try:
                job_state = dict(shared_state.get(job_id, {}))
                if job_state.get("cancelled", False):
                    logger.info(f"Job {job_id}: cancelled at page {page_index + 1}/{total_pages}")
                    doc.close()
                    return ExtractionResult(
                        error="Job was cancelled.",
                        page_count=page_index,
                    )
            except Exception:
                pass
            
            # --- Update progress ---
            try:
                state = dict(shared_state.get(job_id, {}))
                state.update({"page": page_index + 1, "total": total_pages})
                shared_state[job_id] = state
            except Exception:
                pass
            
            page = doc[page_index]
            
            try:
                if _is_native_page(page):
                    # Native page: direct text + links + images
                    text, links, image_paths = _extract_native_page(
                        page, page_index, doc, embed_dir
                    )
                    if text:
                        all_text_parts.append(text)
                    all_links.extend(links)
                    all_image_paths.extend(image_paths)
                    engines_used.append("native")
                
                else:
                    # Scanned page: render → OCR
                    try:
                        pil_image = _render_page_to_pil(page)
                        ocr_text, ocr_confidence, engine_used = merge_ocr_results(
                            pil_image, config_dict
                        )
                        if ocr_text:
                            all_text_parts.append(ocr_text)
                        ocr_confidences.append(ocr_confidence)
                        engines_used.append(engine_used)
                    except Exception as ocr_err:
                        logger.warning(f"OCR failed for page {page_index + 1}: {ocr_err}")
                
                # Tables: run pdfplumber on every page regardless of type
                tables = _extract_tables_pdfplumber(file_path, page_index)
                all_tables.extend(tables)
            
            except Exception as page_err:
                logger.warning(f"Failed to process page {page_index + 1}: {page_err}")
        
        doc.close()
        
        # Deduplicate links
        seen_links = set()
        unique_links = []
        for link in all_links:
            if link not in seen_links:
                seen_links.add(link)
                unique_links.append(link)
        
        # Aggregate metadata
        full_text = "\n\n".join(part for part in all_text_parts if part)
        
        # Mean confidence across all OCR pages
        mean_confidence = (
            sum(ocr_confidences) / len(ocr_confidences) if ocr_confidences else 0.0
        )
        
        # Determine primary engine used
        if engines_used:
            non_native = [e for e in engines_used if e != "native"]
            if non_native:
                # Most common non-native engine
                primary_engine = max(set(non_native), key=non_native.count)
            else:
                primary_engine = "native"
        else:
            primary_engine = "native"
        
        return ExtractionResult(
            text=full_text,
            links=unique_links,
            tables=all_tables,
            embedded_image_paths=all_image_paths,
            confidence=mean_confidence,
            engine_used=primary_engine,
            page_count=total_pages,
            file_type="application/pdf",
        )
    
    except Exception as e:
        logger.error(f"PDF extraction failed: {e}", exc_info=True)
        try:
            doc.close()
        except Exception:
            pass
        return ExtractionResult(error=str(e))
