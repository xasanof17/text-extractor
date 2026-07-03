"""Unit tests for text/link/table extractors."""

import pytest


class TestTextExtractor:
    def test_strips_control_characters(self):
        from bot.extractors.text_extractor import clean_text
        assert "\x00" not in clean_text("hello\x00world")
        assert "\x0b" not in clean_text("hello\x0bworld")

    def test_preserves_rtl_markers(self):
        from bot.extractors.text_extractor import clean_text
        rtl = "\u200f\u200eمرحبا"
        result = clean_text(rtl)
        assert "\u200f" in result
        assert "مرحبا" in result

    def test_collapses_excess_blank_lines(self):
        from bot.extractors.text_extractor import clean_text
        result = clean_text("a\n\n\n\n\nb")
        assert result.count("\n") <= 3  # at most 2 blank lines → \n\n

    def test_nfc_normalization(self):
        import unicodedata
        from bot.extractors.text_extractor import clean_text
        # Decomposed form of 'é'
        decomposed = "e\u0301"
        result = clean_text(decomposed)
        assert unicodedata.is_normalized("NFC", result)

    def test_returns_empty_on_empty_input(self):
        from bot.extractors.text_extractor import clean_text
        assert clean_text("") == ""
        assert clean_text("   ") == ""


class TestLinkExtractor:
    def test_extracts_https_url(self):
        from bot.extractors.link_extractor import extract_links
        links = extract_links("Check out https://example.com for details.")
        assert "https://example.com" in links

    def test_extracts_multiple_urls(self):
        from bot.extractors.link_extractor import extract_links
        text = "See https://a.com and https://b.org/path?q=1"
        links = extract_links(text)
        assert len(links) == 2

    def test_deduplicates_urls(self):
        from bot.extractors.link_extractor import extract_links
        text = "https://example.com https://example.com"
        assert len(extract_links(text)) == 1

    def test_strips_trailing_punctuation(self):
        from bot.extractors.link_extractor import extract_links
        links = extract_links("Visit https://example.com.")
        assert all(not u.endswith(".") for u in links)

    def test_ignores_invalid_urls(self):
        from bot.extractors.link_extractor import extract_links
        assert extract_links("not a url, just text") == []

    def test_returns_empty_on_empty_input(self):
        from bot.extractors.link_extractor import extract_links
        assert extract_links("") == []


class TestTableExtractor:
    def test_generates_markdown_table(self):
        from bot.extractors.table_extractor import format_table
        rows = [["Name", "Age"], ["Alice", "30"], ["Bob", "25"]]
        result = format_table(rows)
        assert "Name" in result["markdown"]
        assert "|" in result["markdown"]
        assert "---" in result["markdown"]

    def test_preserves_json_rows(self):
        from bot.extractors.table_extractor import format_table
        rows = [["A", "B"], ["1", "2"]]
        result = format_table(rows)
        assert result["json"] == [["A", "B"], ["1", "2"]]

    def test_handles_empty_table(self):
        from bot.extractors.table_extractor import format_table
        result = format_table([])
        assert result["markdown"] == ""
        assert result["json"] == []

    def test_handles_ragged_rows(self):
        from bot.extractors.table_extractor import format_table
        rows = [["A", "B", "C"], ["1", "2"]]  # Second row missing last cell
        result = format_table(rows)
        assert result["markdown"] != ""  # Should not crash


class TestLangDetect:
    def test_returns_user_preference(self):
        from bot.utils.lang_detect import detect_language
        assert detect_language("any text", user_preference="ar") == "ar"

    def test_auto_detects_english(self):
        from bot.utils.lang_detect import detect_language
        result = detect_language("The quick brown fox jumps over the lazy dog.")
        assert result == "en"

    def test_returns_unknown_on_short_text(self):
        from bot.utils.lang_detect import detect_language
        assert detect_language("hi") == "unknown"

    def test_returns_unknown_on_empty(self):
        from bot.utils.lang_detect import detect_language
        assert detect_language("") == "unknown"
