import asyncio
from bot.handlers.file_handler import _send_message_safe

class DummyBot:
    def __init__(self):
        self.calls = []

    async def send_message(self, chat_id, text, **kwargs):
        self.calls.append((chat_id, text, kwargs))
        if kwargs.get("parse_mode") == "MarkdownV2" and len(self.calls) == 1:
            raise Exception("bad markdown")
        return {"ok": True}

async def main():
    bot = DummyBot()
    await _send_message_safe(bot, 123, "hi", parse_mode="MarkdownV2")
    print(len(bot.calls))
    print(bot.calls[1][2])

asyncio.run(main())
