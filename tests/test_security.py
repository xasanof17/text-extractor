"""Security gate tests: MIME validation, ZIP bomb/slip/depth."""

import os
import zipfile
import tempfile
from pathlib import Path
import pytest

from bot.security.file_validator import SecurityError, check_file_size


class TestFileSizeCheck:
    def test_rejects_oversized_file(self):
        with pytest.raises(SecurityError, match="too large"):
            check_file_size(15 * 1024 * 1024, max_mb=10)

    def test_accepts_file_within_limit(self):
        check_file_size(5 * 1024 * 1024, max_mb=10)  # no raise


class TestZipGuard:
    def _make_zip(self, path: Path, members: dict, compress: bool = False) -> str:
        """Helper: create a ZIP with given {name: content} members."""
        zip_path = str(path / "test.zip")
        mode = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
        with zipfile.ZipFile(zip_path, "w", mode) as zf:
            for name, content in members.items():
                zf.writestr(name, content)
        return zip_path

    def test_rejects_zip_bomb(self, tmp_path):
        from bot.security.zip_guard import validate_zip_file

        # Create a ZIP whose uncompressed total exceeds the limit
        large_content = "x" * (10 * 1024 * 1024)  # 10MB per file
        zip_path = self._make_zip(tmp_path, {f"file{i}.txt": large_content for i in range(60)})

        config = {"max_decompressed_mb": 500, "max_zip_files": 100, "max_zip_depth": 3}
        with pytest.raises(SecurityError, match="bomb"):
            validate_zip_file(zip_path, config)

    def test_rejects_too_many_files(self, tmp_path):
        from bot.security.zip_guard import validate_zip_file

        zip_path = self._make_zip(tmp_path, {f"f{i}.txt": "x" for i in range(150)})
        config = {"max_decompressed_mb": 500, "max_zip_files": 100, "max_zip_depth": 3}
        with pytest.raises(SecurityError, match="too many files"):
            validate_zip_file(zip_path, config)

    def test_rejects_path_traversal(self, tmp_path):
        from bot.security.zip_guard import safe_extract_zip

        # Manually craft a ZIP with a traversal path
        zip_path = str(tmp_path / "evil.zip")
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("../../../../etc/passwd", "root:x:0:0")

        extract_dir = tmp_path / "extract"
        extract_dir.mkdir()
        config = {"max_decompressed_mb": 500, "max_zip_files": 100, "max_zip_depth": 3}

        with pytest.raises(SecurityError, match="traversal"):
            safe_extract_zip(zip_path, extract_dir, config)

    def test_accepts_valid_zip(self, tmp_path):
        from bot.security.zip_guard import validate_zip_file, safe_extract_zip

        zip_path = self._make_zip(tmp_path, {"a.txt": "hello", "b.txt": "world"})
        config = {"max_decompressed_mb": 500, "max_zip_files": 100, "max_zip_depth": 3}

        validate_zip_file(zip_path, config)  # no raise
        extract_dir = tmp_path / "out"
        extract_dir.mkdir()
        result = safe_extract_zip(zip_path, extract_dir, config)
        assert len(result["extracted_files"]) == 2
