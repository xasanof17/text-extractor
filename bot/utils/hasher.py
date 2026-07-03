"""
SHA-256 file hashing for the extraction cache.

Used in file_handler.py (main process) before dispatching to workers.
Cache is per-user — same file from two different users is processed independently.
"""

import hashlib


def hash_file(file_path: str, chunk_size: int = 65536) -> str:
    """
    Compute the SHA-256 hex digest of a file using streaming reads.
    
    Args:
        file_path: Path to the file
        chunk_size: Read chunk size in bytes (default: 64KB)
    
    Returns:
        Lowercase hex string of the SHA-256 digest
    """
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()
