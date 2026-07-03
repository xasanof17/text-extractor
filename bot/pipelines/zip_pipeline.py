"""
ZIP archive extraction pipeline.

Recursively extracts all files from a ZIP archive, dispatching each file to the
appropriate pipeline based on MIME type. Handles nested ZIPs up to max_zip_depth.

Input: extract_dir — the directory where zip_guard has already validated and extracted
       the ZIP contents (validation happened in the main process before worker dispatch).

⚠️ NO database imports. Runs inside ProcessPoolExecutor workers.
   Returns only picklable ExtractionResult.
"""

import logging
import os
import tempfile
import zipfile
from typing import Any, Dict, List

from bot.pipelines.base import ExtractionResult

logger = logging.getLogger(__name__)


def _detect_mime_type(file_path: str) -> str:
    """
    Detect MIME type using python-magic.
    
    Args:
        file_path: Path to the file
    
    Returns:
        MIME type string, or "application/octet-stream" on failure
    """
    try:
        import magic
        mime = magic.Magic(mime=True)
        return mime.from_file(file_path)
    except Exception as e:
        logger.debug(f"MIME detection failed for {file_path}: {e}")
        return "application/octet-stream"


def _merge_results(results: List[ExtractionResult]) -> ExtractionResult:
    """
    Merge multiple ExtractionResults into a single result.
    
    Args:
        results: List of ExtractionResult objects
    
    Returns:
        Single merged ExtractionResult
    """
    all_text: List[str] = []
    all_links: List[str] = []
    all_tables: List[Dict[str, Any]] = []
    all_images: List[str] = []
    
    all_confidences: List[float] = []
    all_engines: List[str] = []
    errors: List[str] = []
    
    total_pages = 0
    
    for result in results:
        if result.error:
            errors.append(result.error)
            continue
        
        if result.text:
            all_text.append(result.text)
        
        all_links.extend(result.links)
        all_tables.extend(result.tables)
        all_images.extend(result.embedded_image_paths)
        
        if result.confidence > 0:
            all_confidences.append(result.confidence)
        
        if result.engine_used:
            all_engines.append(result.engine_used)
        
        total_pages += result.page_count
    
    # Deduplicate links
    seen_links = set()
    unique_links = []
    for link in all_links:
        if link not in seen_links:
            seen_links.add(link)
            unique_links.append(link)
    
    # Aggregate metadata
    mean_confidence = (
        sum(all_confidences) / len(all_confidences) if all_confidences else 0.0
    )
    
    primary_engine = None
    if all_engines:
        # Most common engine
        primary_engine = max(set(all_engines), key=all_engines.count)
    
    # Combine errors
    error_message = None
    if errors:
        error_message = "Some files failed: " + "; ".join(errors[:3])  # Truncate to 3
    
    return ExtractionResult(
        text="\n\n---\n\n".join(all_text),
        links=unique_links,
        tables=all_tables,
        embedded_image_paths=all_images,
        confidence=mean_confidence,
        engine_used=primary_engine,
        page_count=total_pages,
        error=error_message,
        file_type="application/zip",
    )


def _dispatch_to_pipeline(
    file_path: str,
    mime_type: str,
    config_dict: dict,
    job_id: str,
    shared_state: Any,
    depth: int,
) -> ExtractionResult:
    """
    Route a file to the correct extraction pipeline based on MIME type.
    
    Args:
        file_path: Path to the file
        mime_type: MIME type
        config_dict: Config dict
        job_id: Job ID
        shared_state: Shared state proxy
        depth: Current recursion depth
    
    Returns:
        ExtractionResult from the appropriate pipeline
    """
    # Import pipelines locally to avoid circular imports
    # (Each pipeline is a module-level function, safe to import here)
    
    # PDF
    if mime_type == "application/pdf":
        from bot.pipelines.pdf_pipeline import extract_pdf
        return extract_pdf(file_path, config_dict, job_id, shared_state)
    
    # Office documents
    office_mimes = {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/msword",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-excel",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/vnd.ms-powerpoint",
    }
    if mime_type in office_mimes:
        from bot.pipelines.office_pipeline import extract_office
        return extract_office(file_path, mime_type, config_dict, job_id, shared_state)
    
    # Plain text and HTML
    text_mimes = {
        "text/plain",
        "text/csv",
        "application/csv",
        "text/html",
        "application/xhtml+xml",
    }
    if mime_type in text_mimes:
        from bot.pipelines.text_pipeline import extract_text_file
        return extract_text_file(file_path, mime_type, config_dict, job_id, shared_state)
    
    # Nested ZIP
    if mime_type == "application/zip":
        max_depth = int(config_dict.get("max_zip_depth", 2))
        if depth >= max_depth:
            return ExtractionResult(
                error=f"Nested ZIP depth limit reached ({max_depth})"
            )
        
        # Extract nested ZIP to a new temp dir
        nested_extract_dir = tempfile.mkdtemp(prefix=f"nested_zip_{depth}_")
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                zf.extractall(nested_extract_dir)
        except Exception as e:
            return ExtractionResult(error=f"Failed to extract nested ZIP: {e}")
        
        # Recursively process
        return extract_zip(nested_extract_dir, config_dict, job_id, shared_state, depth + 1)
    
    # Images: skip (not implemented in this task set)
    if mime_type.startswith("image/"):
        return ExtractionResult(
            error="Image extraction not yet implemented (coming in image pipeline task)"
        )
    
    # Unsupported type
    return ExtractionResult(
        error=f"Unsupported file type: {mime_type}"
    )


def extract_zip(
    extract_dir: str,
    config_dict: dict,
    job_id: str,
    shared_state: Any,
    depth: int = 0,
) -> ExtractionResult:
    """
    Extract all files from an already-extracted ZIP directory.
    
    The zip_guard has already validated the ZIP in the main process and extracted
    it to extract_dir. This function walks the directory, detects MIME types, and
    dispatches each file to the correct pipeline.
    
    Nested ZIPs are extracted recursively up to max_zip_depth.
    
    Args:
        extract_dir: Directory where ZIP contents have been extracted
        config_dict: Configuration dict (includes max_zip_depth)
        job_id: Job identifier for cancel checks
        shared_state: Multiprocessing Manager dict proxy
        depth: Current recursion depth (default 0)
    
    Returns:
        Merged ExtractionResult from all files
    """
    results: List[ExtractionResult] = []
    
    # Walk the extracted directory
    for root, dirs, files in os.walk(extract_dir):
        for filename in files:
            # --- Cancel check ---
            try:
                job_state = dict(shared_state.get(job_id, {}))
                if job_state.get("cancelled", False):
                    logger.info(f"Job {job_id}: cancelled during ZIP extraction")
                    return ExtractionResult(
                        error="Job was cancelled.",
                        file_type="application/zip",
                    )
            except Exception:
                pass
            
            file_path = os.path.join(root, filename)
            
            # Detect MIME type
            mime_type = _detect_mime_type(file_path)
            logger.debug(f"ZIP: processing {filename} (MIME: {mime_type})")
            
            # Dispatch to appropriate pipeline
            try:
                result = _dispatch_to_pipeline(
                    file_path,
                    mime_type,
                    config_dict,
                    job_id,
                    shared_state,
                    depth,
                )
                results.append(result)
            except Exception as e:
                logger.warning(f"ZIP: failed to process {filename}: {e}")
                results.append(ExtractionResult(error=f"{filename}: {e}"))
    
    # If no files were processed, return error
    if not results:
        return ExtractionResult(
            error="ZIP archive is empty or contains no supported files",
            file_type="application/zip",
        )
    
    # Merge all results
    return _merge_results(results)
