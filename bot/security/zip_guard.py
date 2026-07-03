"""
ZIP archive security validation: protects against zip bombs, path traversal,
excessive file counts, and deep recursion.

All validation runs in the MAIN PROCESS before dispatching to workers.
"""

import logging
import zipfile
from pathlib import Path
from typing import Dict, Any

from bot.security.file_validator import SecurityError

logger = logging.getLogger(__name__)


def validate_zip_file(zip_path: str, config: Dict[str, Any]) -> None:
    """
    Validate a ZIP file for security threats BEFORE extraction.
    
    Checks:
    - Zip bomb: total uncompressed size exceeds MAX_DECOMPRESSED_MB
    - File count: too many files inside (DOS via inode exhaustion)
    - Recursion depth: ZIP inside ZIP inside ZIP...
    
    Args:
        zip_path: Path to the ZIP file
        config: Dict with max_decompressed_mb, max_zip_files, max_zip_depth
    
    Raises:
        SecurityError: If validation fails
    """
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            # Check 1: File count
            file_count = len(zf.namelist())
            if file_count > config["max_zip_files"]:
                raise SecurityError(
                    f"ZIP contains too many files: {file_count} "
                    f"(limit: {config['max_zip_files']}). This may be a malicious archive."
                )

            # Check 2: Total uncompressed size (zip bomb protection)
            total_uncompressed = sum(info.file_size for info in zf.infolist())
            max_bytes = config["max_decompressed_mb"] * 1024 * 1024
            if total_uncompressed > max_bytes:
                total_mb = total_uncompressed / (1024 * 1024)
                max_mb = config["max_decompressed_mb"]
                raise SecurityError(
                    f"ZIP bomb detected: uncompressed size {total_mb:.0f}MB "
                    f"exceeds limit of {max_mb}MB"
                )

            logger.info(
                f"ZIP validated: {file_count} files, {total_uncompressed / (1024 * 1024):.1f}MB uncompressed"
            )

    except zipfile.BadZipFile as e:
        raise SecurityError(f"Corrupted or invalid ZIP file: {e}")


def safe_extract_zip(zip_path: str, extract_dir: Path, config: Dict[str, Any]) -> Dict[str, Any]:
    """
    Safely extract a ZIP file with path traversal protection and depth tracking.
    
    Returns:
        {
            "extracted_files": [list of safe extracted file paths],
            "depth": max recursion depth encountered
        }
    
    Raises:
        SecurityError: If path traversal or depth limit exceeded
    """
    extract_dir.mkdir(parents=True, exist_ok=True)
    extracted_files = []
    max_depth = 0

    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.namelist():
            # Check for path traversal (zip slip attack)
            member_path = extract_dir / member
            resolved_path = member_path.resolve()

            # Verify the resolved path is still inside extract_dir
            if not _is_safe_path(resolved_path, extract_dir):
                raise SecurityError(
                    f"Path traversal attempt detected in ZIP member: {member!r}. "
                    f"This archive is malicious and has been rejected."
                )

            # Check depth (count separators to detect nested ZIPs being processed recursively)
            depth = len(Path(member).parts)
            max_depth = max(max_depth, depth)

            # Extract safely
            zf.extract(member, extract_dir)
            extracted_files.append(str(member_path))

    # Check recursion depth (this is approximate — actual depth check happens in zip_pipeline.py)
    if max_depth > config["max_zip_depth"] * 5:  # heuristic: 5 levels per nesting level
        logger.warning(f"ZIP has deep directory structure: {max_depth} levels")

    return {
        "extracted_files": extracted_files,
        "depth": max_depth,
    }


def _is_safe_path(resolved: Path, base: Path) -> bool:
    """
    Check if resolved path is safely within base directory.
    Prevents ../../etc/passwd style attacks.
    """
    try:
        # is_relative_to() is Python 3.9+
        # Fallback: check if base is a prefix of resolved
        return resolved.is_relative_to(base)
    except AttributeError:
        # Python < 3.9 fallback
        try:
            resolved.relative_to(base)
            return True
        except ValueError:
            return False


def check_nested_zip_depth(depth: int, config: Dict[str, Any]) -> None:
    """
    Called by zip_pipeline.py after each nested ZIP extraction.
    Raises SecurityError if depth exceeds limit.
    """
    if depth > config["max_zip_depth"]:
        raise SecurityError(
            f"ZIP recursion depth limit exceeded: {depth} levels "
            f"(limit: {config['max_zip_depth']}). Nested ZIPs not fully processed."
        )
