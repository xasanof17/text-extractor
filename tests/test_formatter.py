"""Tests for Telegram and file formatters."""

import pytest


class TestTelegramFormatter:
    def test_returns_list_of_strings(self, sample_extraction_result):
        from bot.formatter.telegram_formatter import format_result
        result = format_result(sample_extraction_result)
        assert isinstance(result, list)
        assert all(isinstance(m, str) for m in result)

    def test_each_message_within_limit(self, sample_extraction_result):
        from bot.formatter.telegram_formatter import format_result
        messages = format_result(sample_extraction_result)
        assert all(len(m) <= 4096 for m in messages)

    def test_long_text_is_split(self):
        from bot.formatter.telegram_formatter import format_result
        from bot.pipelines.base import ExtractionResult
        long_result = ExtractionResult(text="word " * 2000, confidence=90.0, engine_used="tesseract")
        messages = format_result(long_result)
        assert len(messages) >= 2
        assert all(len(m) <= 4096 for m in messages)

    def test_low_confidence_shows_warning(self):
        from bot.formatter.telegram_formatter import format_result
        from bot.pipelines.base import ExtractionResult
        r = ExtractionResult(text="some text", confidence=40.0, engine_used="tesseract")
        combined = " ".join(format_result(r))
        assert "confidence" in combined.lower() or "low" in combined.lower()

    def test_error_result_shows_error(self):
        from bot.formatter.telegram_formatter import format_result
        from bot.pipelines.base import ExtractionResult
        r = ExtractionResult(error="file is corrupted")
        combined = " ".join(format_result(r))
        assert "Error" in combined or "error" in combined.lower()

    def test_empty_sections_omitted(self):
        from bot.formatter.telegram_formatter import format_result
        from bot.pipelines.base import ExtractionResult
        r = ExtractionResult(text="hello", links=[], tables=[])
        combined = " ".join(format_result(r))
        assert "Links" not in combined
        assert "Tables" not in combined

    def test_arabic_language_includes_rtl_marker(self):
        from bot.formatter.telegram_formatter import format_result
        from bot.pipelines.base import ExtractionResult
        r = ExtractionResult(text="مرحبا", language="ar", confidence=90.0, engine_used="tesseract")
        combined = " ".join(format_result(r))
        assert "\u200f" in combined  # RTL mark


class TestFileFormatter:
    def test_txt_contains_text(self, sample_extraction_result):
        from bot.formatter.file_formatter import generate_txt
        txt = generate_txt(sample_extraction_result)
        assert "Hello world" in txt

    def test_txt_contains_links(self, sample_extraction_result):
        from bot.formatter.file_formatter import generate_txt
        txt = generate_txt(sample_extraction_result)
        assert "https://example.com" in txt

    def test_json_is_valid(self, sample_extraction_result):
        import json
        from bot.formatter.file_formatter import generate_json
        output = generate_json(sample_extraction_result)
        parsed = json.loads(output)
        assert parsed["text"] == sample_extraction_result.text

    def test_json_excludes_sensitive_fields(self, sample_extraction_result):
        import json
        from bot.formatter.file_formatter import generate_json
        parsed = json.loads(generate_json(sample_extraction_result))
        assert "file_hash" not in parsed
        assert "embedded_image_paths" not in parsed

    def test_txt_error_result(self):
        from bot.formatter.file_formatter import generate_txt
        from bot.pipelines.base import ExtractionResult
        r = ExtractionResult(error="test error")
        txt = generate_txt(r)
        assert "ERROR" in txt
