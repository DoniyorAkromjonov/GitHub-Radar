"""Read configured Telegram sources through an authorized Telethon user session."""
import asyncio
import json
import logging
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlparse

from telethon import TelegramClient
from telethon.errors import FloodWaitError, RPCError

log = logging.getLogger(__name__)
GITHUB_RE = re.compile(r"https?://(?:www\.)?github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", re.I)


class TelegramParser:
    def __init__(self, api_id: int, api_hash: str, phone: str, max_messages: int, session_path: Path):
        # Telethon stores sessions in a SQLite file named <session>.session and
        # does not create its parent directory. Resolve paths relative to the
        # current project path before initializing the client (Windows-safe).
        requested_path = Path(session_path).expanduser().resolve()
        if requested_path.exists() and requested_path.is_dir():
            raise ValueError(
                f"Telethon session path must be a file name, not a directory: {requested_path}. "
                "Pass a session file path such as sessions/github_radar."
            )
        session_file = requested_path if requested_path.suffix.lower() == ".session" else requested_path.with_name(requested_path.name + ".session")
        if session_file.exists() and session_file.is_dir():
            raise ValueError(f"Telethon session file path points to a directory: {session_file}")

        try:
            session_file.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise OSError(
                f"Cannot create Telethon session directory '{session_file.parent}': {exc}. "
                "Check that the path is writable and that no file occupies a parent directory."
            ) from exc
        if not session_file.parent.is_dir():
            raise NotADirectoryError(f"Telethon session parent is not a directory: {session_file.parent}")

        log.info("Telethon session file: %s", session_file)
        if session_file.exists():
            self._check_existing_session(session_file)
        try:
            self.client = TelegramClient(str(session_file), api_id, api_hash)
        except (sqlite3.Error, OSError) as exc:
            raise RuntimeError(
                f"Could not open Telethon session '{session_file}': {exc}. "
                "Check file permissions and whether another process is using the session. "
                "The existing session was not removed."
            ) from exc
        self.session_path = session_file
        self.phone = phone
        self.max_messages = max_messages

    @staticmethod
    def _check_existing_session(session_file: Path) -> None:
        """Check an existing session without modifying or replacing it."""
        try:
            connection = sqlite3.connect(
                f"{session_file.as_uri()}?mode=ro", uri=True, timeout=2
            )
            try:
                result = connection.execute("PRAGMA quick_check").fetchone()
                if not result or result[0] != "ok":
                    detail = result[0] if result else "no result from SQLite"
                    raise RuntimeError(
                        f"Telethon session appears corrupted: '{session_file}' ({detail}). "
                        "Back up the file and repair it manually; it was not deleted."
                    )
            finally:
                connection.close()
        except RuntimeError:
            raise
        except sqlite3.DatabaseError as exc:
            raise RuntimeError(
                f"Cannot read Telethon session '{session_file}'; it may be corrupted or locked by another process: {exc}. "
                "Close other GitHub Radar instances or restore the session from a backup. "
                "The session file was not deleted."
            ) from exc
        except OSError as exc:
            raise RuntimeError(
                f"Cannot access Telethon session '{session_file}': {exc}. "
                "Check permissions and whether another process is using the file. "
                "The session file was not deleted."
            ) from exc

    async def connect(self):
        await self.client.start(phone=self.phone)
        log.info("Telethon connected")

    async def disconnect(self):
        if self.client.is_connected():
            await self.client.disconnect()

    @staticmethod
    def _sources() -> list[str]:
        path = Path(__file__).resolve().parents[1] / "sources.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            channels = data.get("channels", [])
            if not isinstance(channels, list) or not all(isinstance(x, str) for x in channels):
                raise ValueError("channels must be a list of strings")
            return channels
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            log.error("Cannot read sources.json: %s", exc)
            return []

    async def fetch_messages(self, db) -> list[dict]:
        results = []
        for source in self._sources():
            try:
                entity = await self.client.get_entity(source)
                channel_name = getattr(entity, "username", None) or getattr(entity, "title", source)
                async for msg in self.client.iter_messages(entity, limit=self.max_messages):
                    body = msg.message or ""
                    if not body:
                        continue
                    username = getattr(entity, "username", None)
                    link = f"https://t.me/{username}/{msg.id}" if username else ""
                    if not db.record_message(str(channel_name), msg.id, body, link):
                        continue
                    results.append({"channel": str(channel_name), "message_id": msg.id, "text": body,
                                    "url": link, "date": msg.date.isoformat() if msg.date else "",
                                    "links": list(dict.fromkeys(GITHUB_RE.findall(body))),
                                    "media": type(msg.media).__name__ if msg.media else None})
            except FloodWaitError as exc:
                log.warning("Telegram flood wait for %s: %s seconds", source, exc.seconds)
                await asyncio.sleep(min(exc.seconds, 120))
            except (RPCError, ValueError, OSError) as exc:
                log.warning("Skipping Telegram source %s: %s", source, exc)
            except Exception:
                log.exception("Unexpected error reading Telegram source %s", source)
        log.info("Read %d new Telegram messages", len(results))
        return results

    @staticmethod
    def github_links(message: dict) -> list[str]:
        return message["links"]
