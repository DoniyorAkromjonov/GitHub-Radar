"""Telegram channel publisher with HTML formatting."""
import logging

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.types import FSInputFile

log = logging.getLogger(__name__)


class Publisher:
    def __init__(self, token: str, target: str, channel_username: str = ""):
        self.bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
        self.target = int(target) if target.lstrip("-").isdigit() else target
        self.channel_username = channel_username.strip().lstrip("@")
        self._signature_resolved = bool(self.channel_username)

    async def channel_signature(self) -> str:
        if not self._signature_resolved:
            self._signature_resolved = True
            try:
                chat = await self.bot.get_chat(self.target)
                self.channel_username = (chat.username or "").lstrip("@")
            except Exception:
                log.exception("Could not resolve target channel username")
        if not self.channel_username:
            log.warning("Target channel has no public username; set CHANNEL_USERNAME in .env to add it to posts")
            return ""
        return f"\n\n📢 @{self.channel_username}"

    async def publish(self, text: str) -> int:
        result = await self.bot.send_message(chat_id=self.target, text=text, disable_web_page_preview=False)
        log.info("Published Telegram message %s", result.message_id)
        return result.message_id

    async def publish_photo(self, image_path, caption: str) -> int:
        result = await self.bot.send_photo(
            chat_id=self.target,
            photo=FSInputFile(str(image_path)),
            caption=caption,
            disable_notification=False,
        )
        log.info("Published Telegram poster %s", result.message_id)
        return result.message_id

    async def close(self):
        await self.bot.session.close()
