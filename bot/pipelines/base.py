"""
Base data structures and interfaces for all extraction pipelines.

This file defines the shared contract that all pipelines (image, PDF, Office, text)
must satisfy. It MUST be merged to main before opening parallel task branches.
"""

from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any
from abc import ABC, abstractmethod


@dataclass
class ExtractionResult:
    """
    The unified result structure returned by all extraction pipelines.
    
    ⚠️ CRITICAL: This class MUST remain picklable at all times.
    - No lambda functions
    - No threading primitives (Lock, Event, etc.)
    - No coroutines or async objects
    - No database connections
    - Only plain Python types: str, int, float, list, dict, None
    
    This object crosses the process boundary from ProcessPoolExecutor workers
    back to the main event loop process.
    """
    
    # Primary extracted content
    text: str = ""
    links: List[str] = field(default_factory=list)
    tables: List[Dict[str, Any]] = field(default_factory=list)  # List of {"markdown": str, "json": list}
    embedded_image_paths: List[str] = field(default_factory=list)
    
    # Metadata
    language: Optional[str] = None  # ISO 639-1 code (e.g., "en", "ar")
    confidence: float = 0.0  # 0-100, OCR confidence score
    engine_used: Optional[str] = None  # "tesseract", "easyocr", "native", "parser"
    page_count: int = 1
    file_hash: Optional[str] = None  # SHA-256 hex digest
    file_type: Optional[str] = None  # MIME type
    
    # Error handling
    error: Optional[str] = None  # Human-readable error message if extraction failed
    
    def is_success(self) -> bool:
        """Returns True if extraction succeeded (no error)."""
        return self.error is None
    
    def has_content(self) -> bool:
        """Returns True if any extractable content was found."""
        return bool(self.text or self.links or self.tables or self.embedded_image_paths)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to a plain dict for JSON serialization and database storage."""
        return {
            "text": self.text,
            "links": self.links,
            "tables": self.tables,
            "embedded_image_paths": self.embedded_image_paths,
            "language": self.language,
            "confidence": self.confidence,
            "engine_used": self.engine_used,
            "page_count": self.page_count,
            "file_hash": self.file_hash,
            "file_type": self.file_type,
            "error": self.error,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ExtractionResult":
        """Reconstruct from a dict (e.g., from cached DB JSON)."""
        return cls(**data)
    
    @classmethod
    def from_error(cls, error_message: str, file_hash: Optional[str] = None, file_type: Optional[str] = None) -> "ExtractionResult":
        """Create an error result."""
        return cls(error=error_message, file_hash=file_hash, file_type=file_type)


class Pipeline(ABC):
    """
    Abstract base class for all extraction pipelines.
    
    All pipeline implementations run inside ProcessPoolExecutor workers and must:
    - Accept only picklable arguments (no DB connections, no asyncio objects)
    - Return only ExtractionResult (picklable)
    - Never import or call database modules
    - Check cancel token in shared_state between chunks/pages
    - Update progress in shared_state[job_id] = {"page": N, "total": M}
    """
    
    @abstractmethod
    def extract(
        self,
        file_path: str,
        config: Dict[str, Any],
        job_id: str,
        shared_state: Any,  # multiprocessing.Manager().dict() proxy
    ) -> ExtractionResult:
        """
        Extract structured data from a file.
        
        Args:
            file_path: Path to the file to process (local temp file)
            config: Plain dict of configuration values (not the Config object itself)
            job_id: Unique identifier for this job
            shared_state: Multiprocessing-safe dict for progress updates and cancel checks
        
        Returns:
            ExtractionResult with extracted data or error
        """
        pass
