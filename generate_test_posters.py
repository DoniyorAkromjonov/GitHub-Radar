"""Render three local design previews without sending anything to Telegram."""
from pathlib import Path

from poster_generator import render_news, render_repository

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "test_posters"

REPOSITORY = {
    "name": "awesome-selfhosted/awesome-selfhosted",
    "owner": "awesome-selfhosted",
    "url": "https://github.com/awesome-selfhosted/awesome-selfhosted",
    "description": "A list of free software network services and web applications that can be hosted on your own servers.",
    "stars": 341379,
    "forks": 15975,
    "language": "",
    "created_at": "2015-06-01T02:33:17Z",
    "topics": ["self-hosted", "privacy", "free-software", "cloud", "awesome-list"],
    "poster_subtitle": "Каталог свободных сервисов для собственного сервера",
    "poster_summary": "Список свободных сетевых сервисов и веб-приложений, которые можно разместить на собственных серверах.",
}

NEWS = {
    "title": "US Air Force cloud platform reportedly hacked in latest federal breach",
    "headline_ru": "Сообщается о взломе облачной платформы ВВС США",
    "summary": "По сообщениям BleepingComputer, злоумышленники могли получить доступ к вычислительной платформе Cloud One ВВС США. Инцидент произошёл на фоне недавней серии атак на американские госструктуры.",
    "source": "BleepingComputer",
    "published_at": "Fri, 27 Nov 2026 10:09:40 -0500",
    "url": "https://www.bleepingcomputer.com/news/security/us-air-force-cloud-platform-reportedly-hacked-in-latest-federal-breach/",
    "label": "CYBER UPDATE",
    "key_points": [
        "Речь идёт о платформе Cloud One, используемой ВВС США.",
        "Материал связывает инцидент с серией недавних атак на госструктуры.",
        "Подробности о масштабе доступа пока ограничены формулировкой «reportedly».",
    ],
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    paths = [
        render_repository(REPOSITORY, "manga", OUT / "repository_manga_industrial.png"),
        render_repository(REPOSITORY, "minimal", OUT / "repository_minimal_industrial.png"),
        render_news(NEWS, OUT / "news_cinematic_globe.png"),
    ]
    for path in paths:
        print(path)


if __name__ == "__main__":
    main()
