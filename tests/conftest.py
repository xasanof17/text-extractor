"""Shared test fixtures."""

import os
import pickle
import pytest

# Minimal env so config loads without a real token
os.environ.setdefault("BOT_TOKEN", "test:token")
os.environ.setdefault("ADMIN_IDS", "12345")


@pytest.fixture
def sample_extraction_result():
    from bot.pipelines.base import ExtractionResult
    return ExtractionResult(
        text="Hello world. Visit https://example.com for more.",
        links=["https://example.com"],
        tables=[{"markdown": "| A | B |\n|---|---|\n| 1 | 2 |", "json": [["A", "B"], ["1", "2"]]}],
        language="en",
        confidence=92.5,
        engine_used="tesseract",
        page_count=1,
        file_hash="abc123",
        file_type="application/pdf",
    )


@pytest.fixture
def config():
    from bot.config import load_config
    return load_config()
