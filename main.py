"""GitHub Radar autonomous Telegram content bot."""
import asyncio
import logging
from pathlib import Path

from ai.analyzer import Analyzer
from bot.publisher import Publisher
from config import ROOT, load_settings
from database.db import Database
from parsers.github_parser import GitHubParser
from parsers.rss_parser import RSSParser
from parsers.telegram_parser import TelegramParser
from scheduler.tasks import Tasks


def configure_logging():
    log_dir = ROOT / "logs"
    log_dir.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(log_dir / "github_radar.log", encoding="utf-8")])


async def main():
    configure_logging()
    log = logging.getLogger("github_radar")
    try:
        settings = load_settings()
    except ValueError as exc:
        log.error("Configuration error: %s", exc)
        raise SystemExit(2)
    db = Database(ROOT / "bot.db")
    db.open()
    telegram = TelegramParser(settings.api_id, settings.api_hash, settings.phone_number,
                              settings.max_telegram_messages, ROOT / "sessions" / "github_radar")
    publisher = Publisher(settings.bot_token, settings.target_channel_id, settings.channel_username)
    analyzer = Analyzer(settings.openai_api_key, settings.openai_base_url, settings.openai_model)
    rss = RSSParser(ROOT / "rss_sources.json")
    tasks = Tasks(settings, db, GitHubParser(settings.github_token), telegram, analyzer, publisher, rss)
    log.info("GitHub Radar starting")
    try:
        await telegram.connect()
        await tasks.run_forever()
    finally:
        log.info("Shutting down")
        await telegram.disconnect()
        await publisher.close()
        db.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
