"""Tests for ExtractionResult and Config."""

import os
import pickle
import pytest


class TestExtractionResult:
    def test_pickle_roundtrip(self, sample_extraction_result):
        """ExtractionResult must survive pickle (crosses process boundary)."""
        data = pickle.dumps(sample_extraction_result)
        restored = pickle.loads(data)
        assert restored.text == sample_extraction_result.text
        assert restored.links == sample_extraction_result.links
        assert restored.confidence == sample_extraction_result.confidence

    def test_to_dict_from_dict_roundtrip(self, sample_extraction_result):
        d = sample_extraction_result.to_dict()
        restored = type(sample_extraction_result).from_dict(d)
        assert restored.text == sample_extraction_result.text
        assert restored.links == sample_extraction_result.links

    def test_is_success_no_error(self, sample_extraction_result):
        assert sample_extraction_result.is_success() is True

    def test_is_success_with_error(self):
        from bot.pipelines.base import ExtractionResult
        r = ExtractionResult(error="Something went wrong")
        assert r.is_success() is False

    def test_has_content(self, sample_extraction_result):
        assert sample_extraction_result.has_content() is True

    def test_empty_result_has_no_content(self):
        from bot.pipelines.base import ExtractionResult
        assert ExtractionResult().has_content() is False

    def test_from_error_factory(self):
        from bot.pipelines.base import ExtractionResult
        r = ExtractionResult.from_error("Test error", file_hash="abc")
        assert r.error == "Test error"
        assert r.file_hash == "abc"
        assert r.is_success() is False


class TestConfig:
    def test_loads_with_valid_env(self, config):
        assert config.bot_token == "test:token"
        assert 12345 in config.admin_ids

    def test_raises_on_missing_bot_token(self):
        from bot.config import load_config
        original = os.environ.pop("BOT_TOKEN", None)
        try:
            with pytest.raises(ValueError, match="BOT_TOKEN"):
                load_config()
        finally:
            if original:
                os.environ["BOT_TOKEN"] = original

    def test_premium_mb_clamped_without_local_api(self):
        os.environ["MAX_PREMIUM_MB"] = "100"
        os.environ.pop("LOCAL_API_SERVER_URL", None)
        from bot.config import load_config
        cfg = load_config()
        assert cfg.effective_max_premium_mb == 20
        os.environ.pop("MAX_PREMIUM_MB", None)

    def test_premium_mb_not_clamped_with_local_api(self):
        os.environ["MAX_PREMIUM_MB"] = "500"
        os.environ["LOCAL_API_SERVER_URL"] = "http://localhost:8081"
        from bot.config import load_config
        cfg = load_config()
        assert cfg.effective_max_premium_mb == 500
        os.environ.pop("MAX_PREMIUM_MB", None)
        os.environ.pop("LOCAL_API_SERVER_URL", None)

    def test_admin_ids_parsed_correctly(self):
        os.environ["ADMIN_IDS"] = "111,222, 333"
        from bot.config import load_config
        cfg = load_config()
        assert cfg.admin_ids == [111, 222, 333]
