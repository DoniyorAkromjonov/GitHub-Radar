"""Environment configuration and validation."""
from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"Не задана обязательная переменная {name}. Заполните её в .env (см. .env.example).")
    return value


@dataclass(frozen=True)
class Settings:
    bot_token: str
    api_id: int
    api_hash: str
    phone_number: str
    target_channel_id: str
    channel_username: str
    openai_api_key: str
    openai_base_url: str
    openai_model: str
    github_token: str
    post_interval_minutes: int
    post_pause_min_minutes: int
    post_pause_max_minutes: int
    min_repository_stars: int
    max_telegram_messages: int


def load_settings() -> Settings:
    try:
        api_id = int(_required("API_ID"))
        interval = int(os.getenv("POST_INTERVAL_MINUTES", "60"))
        pause_min = int(os.getenv("POST_PAUSE_MIN_MINUTES", "8"))
        pause_max = int(os.getenv("POST_PAUSE_MAX_MINUTES", "10"))
        min_stars = int(os.getenv("MIN_REPOSITORY_STARS", "100"))
        messages = int(os.getenv("MAX_TELEGRAM_MESSAGES", "100"))
    except ValueError as exc:
        raise ValueError(f"Некорректное числовое значение в .env: {exc}") from exc
    if min(interval, pause_min, pause_max, messages) < 1:
        raise ValueError("Интервалы публикации и MAX_TELEGRAM_MESSAGES должны быть больше нуля.")
    if min_stars < 0:
        raise ValueError("MIN_REPOSITORY_STARS не может быть меньше нуля.")
    if pause_max < pause_min:
        raise ValueError("POST_PAUSE_MAX_MINUTES не может быть меньше POST_PAUSE_MIN_MINUTES.")
    target_channel_id = _required("TARGET_CHANNEL_ID")
    channel_username = os.getenv("CHANNEL_USERNAME", "").strip().lstrip("@")
    if not channel_username and target_channel_id.startswith("@"):
        channel_username = target_channel_id[1:]
    return Settings(
        bot_token=_required("BOT_TOKEN"), api_id=api_id, api_hash=_required("API_HASH"),
        phone_number=_required("PHONE_NUMBER"), target_channel_id=target_channel_id,
        channel_username=channel_username,
        openai_api_key=_required("OPENAI_API_KEY"),
        openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip(),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip(),
        github_token=os.getenv("GITHUB_TOKEN", "").strip(), post_interval_minutes=interval,
        post_pause_min_minutes=pause_min, post_pause_max_minutes=pause_max,
        min_repository_stars=min_stars,
        max_telegram_messages=messages,
    )
