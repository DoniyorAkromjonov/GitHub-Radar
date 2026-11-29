"""AI relevance scoring and fact-grounded Russian post generation."""
import json
import logging
import re
from datetime import datetime

from openai import AsyncOpenAI

log = logging.getLogger(__name__)


class Analyzer:
    def __init__(self, api_key: str, base_url: str, model: str):
        self.client = AsyncOpenAI(api_key=api_key, base_url=base_url or None, timeout=45, max_retries=2)
        self.model = model

    async def _complete(self, system: str, payload: dict) -> dict:
        response = await self.client.chat.completions.create(
            model=self.model, temperature=0.5,
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": system}, {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
        )
        content = response.choices[0].message.content or "{}"
        return json.loads(content)

    async def analyze(self, repo: dict, source_context: list[dict] | None = None) -> dict:
        system = """Ты редактор технологического медиа. Оценивай проект только по подтвержденным данным. Не додумывай возможности, популярность или безопасность. Верни JSON: score (целое 0..10), publish (boolean; обычно score>=7), reason (коротко по-русски). Неработающий, подозрительный, дублирующийся или явно пустой проект отклоняй."""
        payload = {"repository": repo, "discovery_context": source_context or []}
        result = await self._complete(system, payload)
        score = max(0, min(10, int(result.get("score", 0))))
        result.update(score=score, publish=bool(result.get("publish", score >= 7)))
        log.info("AI scored %s: %d/10 (%s)", repo.get("name"), score, result.get("reason", ""))
        return result

    async def generate_post(self, repo: dict, context: list[dict] | None = None) -> str:
        system = """Напиши оригинальный Telegram-пост на русском о GitHub-проекте. Используй только подтверждённые факты из JSON, ничего не выдумывай. Сделай текст ясным и конкретным: короткий выразительный заголовок, затем что именно делает проект, 2–3 важные возможности и кому он полезен. Избегай общих фраз, повторов, рекламного тона и длинного вступления. Не добавляй ссылку, звёзды, даты или просмотры — код добавит проверенные данные отдельно. Telegram HTML: разрешены только <b> и <i>, без Markdown. Верни JSON с полями: post (полный текст публикации), banner_subtitle (одна точная короткая фраза по-русски, до 90 символов), banner_description (конкретное описание по-русски, до 220 символов, удобно читаемое на постере). Не добавляй неподтверждённых чисел."""
        result = await self._complete(system, {"repository": repo, "verified_source_context": context or []})
        post = str(result.get("post", "")).strip()
        if not post:
            raise ValueError("AI returned an empty Telegram post")
        repo["poster_subtitle"] = str(result.get("banner_subtitle", "")).strip()
        repo["poster_summary"] = str(result.get("banner_description", "")).strip()

        # Keep the repository URL and metadata deterministic: they must appear
        # even if the model omits them or returns a vague placeholder.
        post = post.replace(repo["url"], "").strip()
        post = re.sub(r"(?im)^\s*(?:🔗\s*)?(?:ссылка на проект|github|репозиторий)\s*[:.]?\s*$", "", post)
        post = post.rstrip("\n -—:")
        release_date = self._format_date(repo.get("release_date"))
        if release_date:
            date_line = f"📅 Последний релиз: {release_date}"
        else:
            created_date = self._format_date(repo.get("created_at"))
            date_line = f"📅 Проект создан: {created_date}" if created_date else "📅 Дата релиза: нет данных"
        stars = f"{int(repo.get('stars') or 0):,}".replace(",", " ")
        footer = (
            "\n\n━━━━━━━━━━━━━━\n"
            f"⭐ Звёзды: {stars}\n"
            f"{date_line}\n"
            "👁 Просмотры GitHub: недоступны публично\n"
            f"🔗 Репозиторий: {repo['url']}"
        )
        # Telegram's hard text limit is 4096 characters; retain the complete
        # footer and link even when the generated description is unusually long.
        available = 4090 - len(footer)
        if len(post) > available:
            post = post[:available - 1].rsplit("\n", 1)[0].rstrip() + "…"
        return post + footer

    async def generate_news_post(self, article: dict) -> str:
        system = """Напиши короткий оригинальный Telegram-пост на русском по IT-новости. Используй только факты из заголовка и краткого описания, ничего не домысливай. Укажи, что произошло и почему это важно читателю, если это подтверждается исходными данными. Не копируй текст источника дословно. Не добавляй ссылку, источник, хэштеги или подпись канала — код добавит их отдельно. Если сведений мало, сделай короткий нейтральный анонс. Разрешены только Telegram HTML-теги <b> и <i>. Верни JSON с единственным полем post."""
        result = await self._complete(system, {"article": article})
        post = str(result.get("post", "")).strip()
        if not post:
            raise ValueError("AI returned an empty news post")
        footer = (
            f"\n\n📰 Источник: {article['source']}\n"
            f"🔗 Читать: {article['url']}"
        )
        available = 4090 - len(footer)
        if len(post) > available:
            post = post[:available - 1].rsplit("\n", 1)[0].rstrip() + "…"
        return post + footer

    @staticmethod
    def _format_date(value: str | None) -> str | None:
        if not value:
            return None
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%d.%m.%Y")
        except (ValueError, AttributeError):
            return None
