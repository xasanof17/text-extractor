"""
Office document extraction pipelines.

Supports:
- DOCX via python-docx
- XLSX via openpyxl
- PPTX via python-pptx

Each extractor handles: text, tables, embedded images, hyperlinks.
Dispatcher function extract_office() routes by MIME type.

⚠️ NO database imports. Runs inside ProcessPoolExecutor workers.
   Returns only picklable ExtractionResult.
"""

import io
import logging
import os
import tempfile
from typing import Any, Dict, List, Tuple

from bot.pipelines.base import ExtractionResult

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# DOCX
# ─────────────────────────────────────────────────────────────────────────────

def extract_docx(
    file_path: str,
    config_dict: dict,
    job_id: str,
    shared_state: Any,
) -> ExtractionResult:
    """
    Extract content from a DOCX file using python-docx.
    
    Extracts:
    - Paragraphs (body text, headings)
    - Tables (as table dicts with markdown + json keys)
    - Embedded images (saved to temp dir, paths returned)
    - Hyperlinks from paragraph runs
    
    Args:
        file_path: Path to the .docx file
        config_dict: Configuration dict
        job_id: Job identifier
        shared_state: Multiprocessing Manager dict proxy
    
    Returns:
        ExtractionResult
    """
    try:
        from docx import Document
        from docx.oxml.ns import qn
        from lxml import etree
        
        doc = Document(file_path)
        
        # --- Extract paragraphs ---
        text_parts: List[str] = []
        for para in doc.paragraphs:
            para_text = para.text.strip()
            if para_text:
                text_parts.append(para_text)
        
        # --- Extract tables ---
        tables: List[Dict[str, Any]] = []
        for table in doc.tables:
            json_table = []
            for row in table.rows:
                row_data = [cell.text.strip() for cell in row.cells]
                json_table.append(row_data)
            
            # Build markdown representation
            md_lines = []
            if json_table:
                md_lines.append("| " + " | ".join(json_table[0]) + " |")
                md_lines.append("|" + "|".join(["---"] * len(json_table[0])) + "|")
                for row in json_table[1:]:
                    md_lines.append("| " + " | ".join(row) + " |")
            
            tables.append({
                "markdown": "\n".join(md_lines),
                "json": json_table,
            })
        
        # --- Extract hyperlinks ---
        links: List[str] = []
        seen_links = set()
        for rel in doc.part.rels.values():
            if "hyperlink" in rel.reltype.lower():
                url = rel._target
                if url and url not in seen_links:
                    seen_links.add(url)
                    links.append(url)
        
        # --- Extract embedded images ---
        embed_dir = tempfile.mkdtemp(prefix="docx_images_")
        image_paths: List[str] = []
        
        for rel in doc.part.rels.values():
            if "image" in rel.reltype.lower():
                try:
                    image_part = rel.target_part
                    ext = os.path.splitext(image_part.partname)[1] or ".png"
                    img_filename = f"img_{len(image_paths) + 1}{ext}"
                    img_path = os.path.join(embed_dir, img_filename)
                    with open(img_path, "wb") as f:
                        f.write(image_part.blob)
                    image_paths.append(img_path)
                except Exception as e:
                    logger.debug(f"DOCX: failed to extract image: {e}")
        
        full_text = "\n\n".join(text_parts)
        
        return ExtractionResult(
            text=full_text,
            links=links,
            tables=tables,
            embedded_image_paths=image_paths,
            engine_used="parser",
            file_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    
    except Exception as e:
        logger.error(f"DOCX extraction failed: {e}", exc_info=True)
        return ExtractionResult(error=str(e))


# ─────────────────────────────────────────────────────────────────────────────
# XLSX
# ─────────────────────────────────────────────────────────────────────────────

def extract_xlsx(
    file_path: str,
    config_dict: dict,
    job_id: str,
    shared_state: Any,
) -> ExtractionResult:
    """
    Extract content from an XLSX file using openpyxl.
    
    Extracts:
    - All sheets as table dicts (with sheet name as context)
    - Cell hyperlinks (collected into links list)
    
    Args:
        file_path: Path to the .xlsx file
        config_dict: Configuration dict
        job_id: Job identifier
        shared_state: Multiprocessing Manager dict proxy
    
    Returns:
        ExtractionResult
    """
    try:
        import openpyxl
        
        wb = openpyxl.load_workbook(file_path, data_only=True)
        
        tables: List[Dict[str, Any]] = []
        links: List[str] = []
        seen_links: set = set()
        text_parts: List[str] = []
        
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            
            # Collect all rows as strings
            json_table: List[List[str]] = []
            for row in ws.iter_rows():
                row_data = []
                for cell in row:
                    # Extract cell value
                    cell_value = ""
                    if cell.value is not None:
                        cell_value = str(cell.value).strip()
                    row_data.append(cell_value)
                    
                    # Extract hyperlink if present
                    if cell.hyperlink and cell.hyperlink.target:
                        url = cell.hyperlink.target.strip()
                        if url and url not in seen_links:
                            seen_links.add(url)
                            links.append(url)
                
                # Only include non-empty rows
                if any(v.strip() for v in row_data):
                    json_table.append(row_data)
            
            if not json_table:
                continue
            
            # Build Markdown table
            md_lines = []
            # Use first row as header
            md_lines.append("| " + " | ".join(json_table[0]) + " |")
            md_lines.append("|" + "|".join(["---"] * len(json_table[0])) + "|")
            for row in json_table[1:]:
                md_lines.append("| " + " | ".join(row) + " |")
            
            tables.append({
                "markdown": f"**Sheet: {sheet_name}**\n\n" + "\n".join(md_lines),
                "json": json_table,
                "sheet_name": sheet_name,
            })
            
            # Add sheet text for full_text
            sheet_text = f"[Sheet: {sheet_name}]\n" + "\n".join(
                " | ".join(row) for row in json_table
            )
            text_parts.append(sheet_text)
        
        wb.close()
        
        full_text = "\n\n".join(text_parts)
        
        return ExtractionResult(
            text=full_text,
            links=links,
            tables=tables,
            embedded_image_paths=[],
            engine_used="parser",
            file_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    
    except Exception as e:
        logger.error(f"XLSX extraction failed: {e}", exc_info=True)
        return ExtractionResult(error=str(e))


# ─────────────────────────────────────────────────────────────────────────────
# PPTX
# ─────────────────────────────────────────────────────────────────────────────

def extract_pptx(
    file_path: str,
    config_dict: dict,
    job_id: str,
    shared_state: Any,
) -> ExtractionResult:
    """
    Extract content from a PPTX file using python-pptx.
    
    Extracts:
    - Slide text (all text frames)
    - Speaker notes
    - Embedded images (saved to temp dir)
    
    Args:
        file_path: Path to the .pptx file
        config_dict: Configuration dict
        job_id: Job identifier
        shared_state: Multiprocessing Manager dict proxy
    
    Returns:
        ExtractionResult
    """
    try:
        from pptx import Presentation
        from pptx.util import Inches
        
        prs = Presentation(file_path)
        
        text_parts: List[str] = []
        embed_dir = tempfile.mkdtemp(prefix="pptx_images_")
        image_paths: List[str] = []
        
        for slide_index, slide in enumerate(prs.slides):
            slide_texts: List[str] = []
            
            # Extract text from all shapes
            for shape in slide.shapes:
                # Text frames
                if shape.has_text_frame:
                    for para in shape.text_frame.paragraphs:
                        para_text = para.text.strip()
                        if para_text:
                            slide_texts.append(para_text)
                
                # Embedded images (pictures)
                if shape.shape_type == 13:  # MSO_SHAPE_TYPE.PICTURE
                    try:
                        image = shape.image
                        ext = image.ext or "png"
                        img_filename = f"slide{slide_index + 1}_img{len(image_paths) + 1}.{ext}"
                        img_path = os.path.join(embed_dir, img_filename)
                        with open(img_path, "wb") as f:
                            f.write(image.blob)
                        image_paths.append(img_path)
                    except Exception as e:
                        logger.debug(f"PPTX: failed to extract image from slide {slide_index + 1}: {e}")
            
            # Speaker notes
            if slide.has_notes_slide:
                notes_frame = slide.notes_slide.notes_text_frame
                if notes_frame:
                    notes_text = notes_frame.text.strip()
                    if notes_text:
                        slide_texts.append(f"[Notes] {notes_text}")
            
            if slide_texts:
                slide_block = f"[Slide {slide_index + 1}]\n" + "\n".join(slide_texts)
                text_parts.append(slide_block)
        
        full_text = "\n\n".join(text_parts)
        
        return ExtractionResult(
            text=full_text,
            links=[],
            tables=[],
            embedded_image_paths=image_paths,
            engine_used="parser",
            page_count=len(prs.slides),
            file_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        )
    
    except Exception as e:
        logger.error(f"PPTX extraction failed: {e}", exc_info=True)
        return ExtractionResult(error=str(e))


# ─────────────────────────────────────────────────────────────────────────────
# Dispatcher
# ─────────────────────────────────────────────────────────────────────────────

# MIME type to extractor mapping
_OFFICE_EXTRACTORS = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": extract_docx,
    "application/msword": extract_docx,
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": extract_xlsx,
    "application/vnd.ms-excel": extract_xlsx,
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": extract_pptx,
    "application/vnd.ms-powerpoint": extract_pptx,
}


def extract_office(
    file_path: str,
    mime_type: str,
    config_dict: dict,
    job_id: str,
    shared_state: Any,
) -> ExtractionResult:
    """
    Dispatch to the correct Office extractor based on MIME type.
    
    Supported MIME types:
    - DOCX: application/vnd.openxmlformats-officedocument.wordprocessingml.document
    - XLSX: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet
    - PPTX: application/vnd.openxmlformats-officedocument.presentationml.presentation
    - Legacy .doc/.xls/.ppt formats are not supported and return an error result
    
    Args:
        file_path: Path to the Office file
        mime_type: MIME type string for dispatch
        config_dict: Configuration dict
        job_id: Job identifier
        shared_state: Multiprocessing Manager dict proxy
    
    Returns:
        ExtractionResult
    """
    extractor = _OFFICE_EXTRACTORS.get(mime_type)
    
    if extractor is None:
        return ExtractionResult(
            error=f"Unsupported Office document type: {mime_type}"
        )
    
    return extractor(file_path, config_dict, job_id, shared_state)
