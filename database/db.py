"""Small SQLite persistence layer."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.conn: sqlite3.Connection | None = None

    def open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS repositories (
          id INTEGER PRIMARY KEY, github_url TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
          description TEXT, stars INTEGER DEFAULT 0, language TEXT, source TEXT,
          discovered_at TEXT NOT NULL, ai_score INTEGER, status TEXT NOT NULL DEFAULT 'new',
          data_json TEXT
        );
        CREATE TABLE IF NOT EXISTS telegram_messages (
          id INTEGER PRIMARY KEY, channel_name TEXT NOT NULL, message_id INTEGER NOT NULL,
          message_text TEXT, message_url TEXT, discovered_at TEXT NOT NULL, processed INTEGER NOT NULL DEFAULT 0,
          UNIQUE(channel_name, message_id)
        );
        CREATE TABLE IF NOT EXISTS published_posts (
          id INTEGER PRIMARY KEY, repository_url TEXT NOT NULL UNIQUE, post_text TEXT NOT NULL,
          telegram_message_id INTEGER, published_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS rss_articles (
          id INTEGER PRIMARY KEY, article_url TEXT NOT NULL UNIQUE, title TEXT NOT NULL,
          summary TEXT, source_name TEXT NOT NULL, published_at TEXT, discovered_at TEXT NOT NULL,
          image_url TEXT, status TEXT NOT NULL DEFAULT 'new'
        );
        CREATE INDEX IF NOT EXISTS idx_posts_published_at ON published_posts(published_at);
        """)
        rss_columns = {row[1] for row in self.conn.execute("PRAGMA table_info(rss_articles)")}
        if "image_url" not in rss_columns:
            self.conn.execute("ALTER TABLE rss_articles ADD COLUMN image_url TEXT")
        self.conn.commit()

    def close(self) -> None:
        if self.conn:
            self.conn.close()
            self.conn = None

    def _db(self) -> sqlite3.Connection:
        if self.conn is None:
            raise RuntimeError("Database is not open")
        return self.conn

    def add_repository(self, repo: dict[str, Any], source: str) -> bool:
        import json
        cur = self._db().execute(
            "INSERT INTO repositories(github_url,name,description,stars,language,source,discovered_at,data_json) "
            "VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(github_url) DO UPDATE SET name=excluded.name, description=excluded.description, "
            "stars=excluded.stars, language=excluded.language, data_json=excluded.data_json",
            (repo["url"], repo["name"], repo.get("description", ""), repo.get("stars", 0), repo.get("language") or "",
             source, datetime.now(timezone.utc).isoformat(), json.dumps(repo, ensure_ascii=False)),
        )
        self._db().commit()
        return cur.rowcount > 0

    def update_repo_analysis(self, url: str, score: int, status: str) -> None:
        self._db().execute("UPDATE repositories SET ai_score=?, status=? WHERE github_url=?", (score, status, url))
        self._db().commit()

    def record_message(self, channel: str, msg_id: int, body: str, url: str) -> bool:
        cur = self._db().execute(
            "INSERT OR IGNORE INTO telegram_messages(channel_name,message_id,message_text,message_url,discovered_at) VALUES(?,?,?,?,?)",
            (channel, msg_id, body, url, datetime.now(timezone.utc).isoformat()),
        )
        self._db().commit()
        return cur.rowcount > 0

    def mark_message_processed(self, channel: str, msg_id: int) -> None:
        self._db().execute("UPDATE telegram_messages SET processed=1 WHERE channel_name=? AND message_id=?", (channel, msg_id))
        self._db().commit()

    def is_published(self, url: str) -> bool:
        return self._db().execute("SELECT 1 FROM published_posts WHERE repository_url=?", (url,)).fetchone() is not None

    def publish(self, url: str, text: str, message_id: int | None) -> None:
        self._db().execute("INSERT INTO published_posts(repository_url,post_text,telegram_message_id,published_at) VALUES(?,?,?,?)",
                           (url, text, message_id, datetime.now(timezone.utc).isoformat()))
        self._db().execute("UPDATE repositories SET status='published' WHERE github_url=?", (url,))
        self._db().commit()

    def add_rss_article(self, article: dict[str, Any]) -> bool:
        cur = self._db().execute(
            "INSERT OR IGNORE INTO rss_articles(article_url,title,summary,source_name,published_at,discovered_at,image_url) "
            "VALUES(?,?,?,?,?,?,?)",
            (article["url"], article["title"], article.get("summary", ""), article["source"],
             article.get("published_at", ""), datetime.now(timezone.utc).isoformat(), article.get("image_url")),
        )
        if cur.rowcount == 0 and article.get("image_url"):
            self._db().execute(
                "UPDATE rss_articles SET image_url=COALESCE(image_url, ?) WHERE article_url=?",
                (article["image_url"], article["url"]),
            )
        self._db().commit()
        return cur.rowcount > 0

    def pending_rss_articles(self, limit: int = 30) -> list[dict[str, Any]]:
        rows = self._db().execute(
            "SELECT article_url,title,summary,source_name,published_at,image_url FROM rss_articles "
            "WHERE status='new' ORDER BY COALESCE(published_at,discovered_at) DESC LIMIT ?", (limit,)
        ).fetchall()
        return [{"url": row[0], "title": row[1], "summary": row[2], "source": row[3],
                 "published_at": row[4], "image_url": row[5]} for row in rows]

    def publish_rss_article(self, url: str) -> None:
        self._db().execute("UPDATE rss_articles SET status='published' WHERE article_url=?", (url,))
        self._db().commit()

    def posts_today(self) -> int:
        today = datetime.now(timezone.utc).date().isoformat()
        return self._db().execute("SELECT COUNT(*) FROM published_posts WHERE substr(published_at,1,10)=?", (today,)).fetchone()[0]

    def pending_repositories(self, limit: int = 30, min_stars: int = 0) -> list[dict[str, Any]]:
        import json
        rows = self._db().execute(
            "SELECT data_json FROM repositories WHERE status IN ('new','analyzed','rejected') AND stars >= ? "
            "ORDER BY stars DESC, discovered_at ASC LIMIT ?",
            (min_stars, limit),
        ).fetchall()
        return [json.loads(row[0]) for row in rows if row[0]]
