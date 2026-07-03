"""
Office file extraction pipelines: DOCX, XLSX, PPTX.

Runs inside ProcessPoolExecutor workers. NO database imports.
"""

import logging
import os
import tempfile
from typing import Any, List, Optional

from bot.pipelines.base import ExtractionResult
from bot.extractors.text_extractor import clean_text
from bot.extractors.link_extractor import extract_links
from bot.extractors.table_extractor import format_table
from bot.utils.lang_detect import detect_language

logger = logging.getLogger(__name__)


def extract_office(
    file_path: str,
    mime_type: str,
    config: dict,
    job_id: str,
    shared_state: Any,
    user_language: Optional[str] = None,
) -> ExtractionResult:
    """Dispatch to the correct office pipeline based on MIME type."""
    _update_progress(shared_state, job_id, 0, 1)

    mime_lower = mime_type.lower()

    if "wordprocessingml" in mime_lower or "msword" in mime_lower:
        return extract_docx(file_path, config, job_id, shared_state, user_language)
    elif "spreadsheetml" in mime_lower or "ms-excel" in mime_lower:
        return extract_xlsx(file_path, config, job_id, shared_state, user_language)
    elif "presentationml" in mime_lower or "ms-powerpoint" in mime_lower:
        return extract_pptx(file_path, config, job_id, shared_state, user_language)
    else:
        return ExtractionResult(error=f"Unsupported office format: {mime_type}")


# ─────────────────────────────────────────────────────────────────────────────
# DOCX
# ─────────────────────────────────────────────────────────────────────────────

def extract_docx(
    file_path: str,
    config: dict,
    job_id: str,
    shared_state: Any,
    user_language: Optional[str] = None,
) -> ExtractionResult:
    """Extract text, tables, links, and embedded images from a DOCX file."""
    try:
        from docx import Document
        from docx.opc.constants import RELATIONSHIP_TYPE as RT

        doc = Document(file_path)
        text_parts: List[str] = []
        all_links: List[str] = []
        all_tables = []
        image_paths: List[str] = []
        temp_dir = tempfile.mkdtemp(prefix="docx_imgs_")

        _update_progress(shared_state, job_id, 0, 1)

        # Paragraphs
        for para in doc.paragraphs:
            if para.text.strip():
                text_parts.append(para.text)

        # Tables
        for table in doc.tables:
            rows = [[cell.text for cell in row.cells] for row in table.rows]
            if rows:
                all_tables.append(format_table(rows))

        # Hyperlinks (from relationships)
        try:
            for rel in doc.part.rels.values():
                if rel.reltype == RT.HYPERLINK:
                    target = rel._target
                    if target and target.startswith(("http://", "https://")):
                        all_links.append(target)
        except Exception:
            pass

        # Embedded images
        try:
            for i, rel in enumerate(doc.part.rels.values()):
                if "image" in rel.reltype.lower():
                    try:
                        img_data = rel.target_part.blob
                        ext = rel.target_part.content_type.split("/")[-1].replace("jpeg", "jpg")
                        img_path = os.path.join(temp_dir, f"img_{i}.{ext}")
                        with open(img_path, "wb") as f:
                            f.write(img_data)
                        image_paths.append(img_path)
                    except Exception:
                        pass
        except Exception:
            pass

        full_text = clean_text("\n".join(text_parts))
        text_links = extract_links(full_text)
        merged_links = list(dict.fromkeys(all_links + text_links))

        _update_progress(shared_state, job_id, 1, 1)

        return ExtractionResult(
            text=full_text,
            links=merged_links,
            tables=all_tables,
            embedded_image_paths=image_paths,
            language=detect_language(full_text, user_language),
            confidence=100.0,
            engine_used="parser",
            page_count=1,
            file_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    except Exception as e:
        logger.error(f"DOCX extraction failed: {e}", exc_info=True)
        return ExtractionResult(error=f"DOCX processing failed: {str(e)}")


# ─────────────────────────────────────────────────────────────────────────────
# XLSX
# ─────────────────────────────────────────────────────────────────────────────

def extract_xlsx(
    file_path: str,
    config: dict,
    job_id: str,
    shared_state: Any,
    user_language: Optional[str] = None,
) -> ExtractionResult:
    """Extract tables, text, and hyperlinks from all sheets in an XLSX file."""
    try:
        import openpyxl

        wb = openpyxl.load_workbook(file_path, data_only=True)
        all_tables = []
        all_links: List[str] = []
        text_parts: List[str] = []
        total_sheets = len(wb.sheetnames)

        for sheet_index, sheet_name in enumerate(wb.sheetnames):
            _update_progress(shared_state, job_id, sheet_index + 1, total_sheets)

            if _is_cancelled(shared_state, job_id):
                break

            ws = wb[sheet_name]

            # Build table rows
            rows = []
            for row in ws.iter_rows(values_only=True):
                str_row = [str(cell) if cell is not None else "" for cell in row]
                if any(cell.strip() for cell in str_row):
                    rows.append(str_row)

            if rows:
                all_tables.append(format_table(rows))
                # Add sheet text for language detection
                text_parts.append(f"[Sheet: {sheet_name}]")
                for row in rows[:3]:  # Sample first 3 rows for text
                    text_parts.append(" | ".join(row))

            # Hyperlinks
            for row in ws.iter_rows():
                for cell in row:
                    if cell.hyperlink and cell.hyperlink.target:
                        target = cell.hyperlink.target
                        if target.startswith(("http://", "https://")):
                            all_links.append(target)

        full_text = clean_text("\n".join(text_parts))
        merged_links = list(dict.fromkeys(all_links + extract_links(full_text)))

        return ExtractionResult(
            text=full_text,
            links=merged_links,
            tables=all_tables,
            language=detect_language(full_text, user_language),
            confidence=100.0,
            engine_used="parser",
            page_count=total_sheets,
            file_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    except Exception as e:
        logger.error(f"XLSX extraction failed: {e}", exc_info=True)
        return ExtractionResult(error=f"XLSX processing failed: {str(e)}")


# ─────────────────────────────────────────────────────────────────────────────
# PPTX
# ─────────────────────────────────────────────────────────────────────────────

def extract_pptx(
    file_path: str,
    config: dict,
    job_id: str,
    shared_state: Any,
    user_language: Optional[str] = None,
) -> ExtractionResult:
    """Extract text, speaker notes, links, and images from a PPTX file."""
    try:
        from pptx import Presentation
        from pptx.util import Pt

        prs = Presentation(file_path)
        text_parts: List[str] = []
        all_links: List[str] = []
        image_paths: List[str] = []
        total_slides = len(prs.slides)
        temp_dir = tempfile.mkdtemp(prefix="pptx_imgs_")

        for slide_num, slide in enumerate(prs.slides):
            _update_progress(shared_state, job_id, slide_num + 1, total_slides)

            if _is_cancelled(shared_state, job_id):
                break

            slide_texts: List[str] = []

            for shape in slide.shapes:
                # Text frames
                if shape.has_text_frame:
                    for para in shape.text_frame.paragraphs:
                        line = para.text.strip()
                        if line:
                            slide_texts.append(line)

                # Hyperlinks in runs
                try:
                    if shape.has_text_frame:
                        for para in shape.text_frame.paragraphs:
                            for run in para.runs:
                                if run.hyperlink and run.hyperlink.address:
                                    addr = run.hyperlink.address
                                    if addr.startswith(("http://", "https://")):
                                        all_links.append(addr)
                except Exception:
                    pass

                # Images
                try:
                    if shape.shape_type == 13:  # MSO_SHAPE_TYPE.PICTURE
                        img_bytes = shape.image.blob
                        ext = shape.image.ext
                        img_path = os.path.join(temp_dir, f"slide{slide_num + 1}_img_{shape.shape_id}.{ext}")
                        with open(img_path, "wb") as f:
                            f.write(img_bytes)
                        image_paths.append(img_path)
                except Exception:
                    pass

            # Speaker notes
            try:
                notes = slide.notes_slide.notes_text_frame.text.strip()
                if notes:
                    slide_texts.append(f"[Notes: {notes}]")
            except Exception:
                pass

            if slide_texts:
                text_parts.append(f"[Slide {slide_num + 1}]\n" + "\n".join(slide_texts))

        full_text = clean_text("\n\n".join(text_parts))
        merged_links = list(dict.fromkeys(all_links + extract_links(full_text)))

        return ExtractionResult(
            text=full_text,
            links=merged_links,
            tables=[],
            embedded_image_paths=image_paths,
            language=detect_language(full_text, user_language),
            confidence=100.0,
            engine_used="parser",
            page_count=total_slides,
            file_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        )
    except Exception as e:
        logger.error(f"PPTX extraction failed: {e}", exc_info=True)
        return ExtractionResult(error=f"PPTX processing failed: {str(e)}")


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
