"""SQLite-backed persistence for per-paper multi-turn chat history and reading notes."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from backend.schemas import normalize_arxiv_id

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "cache" / "chat_store.sqlite3"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical_paper_key(arxiv_id: str) -> str:
    normalized = normalize_arxiv_id(arxiv_id)
    return normalized if normalized else arxiv_id.strip()


class ChatStore:
    """Lightweight SQLite store (WAL mode) for chat messages and paper notes."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    arxiv_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    selected_quote TEXT,
                    conversation_id TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_messages_arxiv_id
                    ON messages(arxiv_id, id);

                CREATE TABLE IF NOT EXISTS notes (
                    arxiv_id TEXT PRIMARY KEY,
                    content TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                """
            )

    def get_messages(self, arxiv_id: str) -> list[dict[str, Any]]:
        key = _canonical_paper_key(arxiv_id)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, arxiv_id, role, content, selected_quote, conversation_id, created_at
                FROM messages
                WHERE arxiv_id = ?
                ORDER BY id ASC
                """,
                (key,),
            ).fetchall()
        return [dict(row) for row in rows]

    def append_message(
        self,
        arxiv_id: str,
        role: Literal["user", "assistant"],
        content: str,
        selected_quote: str | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        key = _canonical_paper_key(arxiv_id)
        created_at = _utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO messages (arxiv_id, role, content, selected_quote, conversation_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (key, role, content, selected_quote, conversation_id, created_at),
            )
            msg_id = cur.lastrowid
        return {
            "id": msg_id,
            "arxiv_id": key,
            "role": role,
            "content": content,
            "selected_quote": selected_quote,
            "conversation_id": conversation_id,
            "created_at": created_at,
        }

    def clear_messages(self, arxiv_id: str) -> None:
        key = _canonical_paper_key(arxiv_id)
        with self._connect() as conn:
            conn.execute("DELETE FROM messages WHERE arxiv_id = ?", (key,))

    def get_last_conversation_id(self, arxiv_id: str) -> str | None:
        key = _canonical_paper_key(arxiv_id)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT conversation_id
                FROM messages
                WHERE arxiv_id = ? AND conversation_id IS NOT NULL AND conversation_id != ''
                ORDER BY id DESC
                LIMIT 1
                """,
                (key,),
            ).fetchone()
        return str(row["conversation_id"]) if row else None

    def get_note(self, arxiv_id: str) -> dict[str, Any]:
        key = _canonical_paper_key(arxiv_id)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT arxiv_id, content, updated_at
                FROM notes
                WHERE arxiv_id = ?
                """,
                (key,),
            ).fetchone()
        if row is None:
            return {
                "arxiv_id": key,
                "content": "",
                "updated_at": None,
            }
        return dict(row)

    def save_note(self, arxiv_id: str, content: str) -> dict[str, Any]:
        key = _canonical_paper_key(arxiv_id)
        updated_at = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO notes (arxiv_id, content, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(arxiv_id) DO UPDATE SET
                    content = excluded.content,
                    updated_at = excluded.updated_at
                """,
                (key, content, updated_at),
            )
        return {
            "arxiv_id": key,
            "content": content,
            "updated_at": updated_at,
        }

    def list_noted_arxiv_ids(self) -> set[str]:
        """Return canonical arXiv IDs that have non-empty personal notes."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT arxiv_id
                FROM notes
                WHERE trim(content) != ''
                """
            ).fetchall()
        result: set[str] = set()
        for row in rows:
            raw_id = str(row["arxiv_id"] or "").strip()
            if not raw_id:
                continue
            result.add(_canonical_paper_key(raw_id))
        return result
