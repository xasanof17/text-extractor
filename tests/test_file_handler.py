import pytest
from telegram.error import BadRequest


class DummyBot:
    def __init__(self):
        self.calls = []

    async def send_message(self, chat_id, text, **kwargs):
        self.calls.append((chat_id, text, kwargs))
        if kwargs.get("parse_mode") == "MarkdownV2" and len(self.calls) == 1:
            raise BadRequest("Can't parse entities")
        return {"ok": True}


@pytest.mark.asyncio
async def test_send_message_safe_falls_back_to_plain_text():
    from bot.handlers.file_handler import _send_message_safe

    bot = DummyBot()
    await _send_message_safe(bot, 123, "📥 *Download extracted data:*", parse_mode="MarkdownV2")

    assert len(bot.calls) == 2
    assert bot.calls[0][2]["parse_mode"] == "MarkdownV2"
    assert "parse_mode" not in bot.calls[1][2]
