import sqlite3
import uuid
from pathlib import Path
from typing import Any
from contextlib import closing


class ConversationStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    def _initialize(self) -> None:
        with closing(self._connect()) as connection, connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                    content TEXT NOT NULL CHECK (length(content) BETWEEN 1 AND 8000),
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                );
                CREATE INDEX IF NOT EXISTS messages_conversation_idx
                    ON messages(conversation_id, id);
                CREATE TABLE IF NOT EXISTS completed_turns (
                    turn_id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    reply TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                );
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    content TEXT NOT NULL CHECK (length(content) BETWEEN 1 AND 1000),
                    category TEXT NOT NULL CHECK (length(category) BETWEEN 1 AND 40),
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                );
                """
            )

    @staticmethod
    def _conversation_id(value: str) -> str:
        try:
            normalized = str(uuid.UUID(value))
        except (ValueError, AttributeError, TypeError) as error:
            raise ValueError("Invalid conversation ID.") from error
        return normalized

    @staticmethod
    def _memory_id(value: str) -> str:
        try:
            normalized = str(uuid.UUID(value))
        except (ValueError, AttributeError, TypeError) as error:
            raise ValueError("Invalid memory ID.") from error
        return normalized

    def recent_messages(self, conversation_id: str, limit: int = 20) -> list[dict[str, str]]:
        conversation_id = self._conversation_id(conversation_id)
        if not 1 <= limit <= 100:
            raise ValueError("Message history limit is invalid.")
        with closing(self._connect()) as connection, connection:
            exists = connection.execute(
                "SELECT 1 FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if not exists:
                return []
            rows = connection.execute(
                """
                SELECT role, content
                FROM (
                    SELECT id, role, content
                    FROM messages
                    WHERE conversation_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                )
                ORDER BY id ASC
                """,
                (conversation_id, limit),
            ).fetchall()
            return [{"role": row["role"], "content": row["content"]} for row in rows]

    def completed_turn(self, turn_id: str) -> dict[str, str] | None:
        with closing(self._connect()) as connection, connection:
            row = connection.execute(
                """
                SELECT conversation_id, reply, created_at
                FROM completed_turns WHERE turn_id = ?
                """,
                (turn_id,),
            ).fetchone()
            if not row:
                return None
            return {
                "conversation_id": row["conversation_id"],
                "reply": row["reply"],
                "created_at": row["created_at"],
            }

    def save_turn(
        self,
        conversation_id: str,
        turn_id: str,
        user_message: str,
        assistant_message: str,
    ) -> dict[str, str]:
        conversation_id = self._conversation_id(conversation_id)
        with closing(self._connect()) as connection, connection:
            existing_turn = connection.execute(
                """
                SELECT conversation_id, reply, created_at
                FROM completed_turns WHERE turn_id = ?
                """,
                (turn_id,),
            ).fetchone()
            if existing_turn:
                if existing_turn["conversation_id"] != conversation_id:
                    raise ValueError("Turn ID is already associated with another conversation.")
                return {
                    "conversation_id": existing_turn["conversation_id"],
                    "reply": existing_turn["reply"],
                    "created_at": existing_turn["created_at"],
                }

            connection.execute(
                "INSERT OR IGNORE INTO conversations (id) VALUES (?)",
                (conversation_id,),
            )
            connection.execute(
                """
                INSERT INTO messages (conversation_id, role, content)
                VALUES (?, 'user', ?), (?, 'assistant', ?)
                """,
                (conversation_id, user_message, conversation_id, assistant_message),
            )
            connection.execute(
                """
                INSERT INTO completed_turns (turn_id, conversation_id, reply)
                VALUES (?, ?, ?)
                """,
                (turn_id, conversation_id, assistant_message),
            )
            turn = connection.execute(
                "SELECT created_at FROM completed_turns WHERE turn_id = ?",
                (turn_id,),
            ).fetchone()
            connection.execute(
                """
                UPDATE conversations
                SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE id = ?
                """,
                (conversation_id,),
            )
            return {
                "conversation_id": conversation_id,
                "reply": assistant_message,
                "created_at": turn["created_at"],
            }

    def list_conversations(self, limit: int = 50) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise ValueError("Conversation list limit is invalid.")
        with closing(self._connect()) as connection, connection:
            rows = connection.execute(
                """
                SELECT c.id, c.created_at, c.updated_at,
                    (SELECT content FROM messages
                     WHERE conversation_id = c.id ORDER BY id LIMIT 1) AS preview
                FROM conversations c
                ORDER BY c.updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        conversation_id = self._conversation_id(conversation_id)
        with closing(self._connect()) as connection, connection:
            conversation = connection.execute(
                "SELECT id, created_at, updated_at FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if not conversation:
                return None
            messages = connection.execute(
                """
                SELECT role, content, created_at
                FROM messages
                WHERE conversation_id = ?
                ORDER BY id
                """,
                (conversation_id,),
            ).fetchall()
            return {
                **dict(conversation),
                "messages": [dict(row) for row in messages],
            }

    def delete_conversation(self, conversation_id: str) -> bool:
        conversation_id = self._conversation_id(conversation_id)
        with closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                "DELETE FROM conversations WHERE id = ?",
                (conversation_id,),
            )
            return cursor.rowcount > 0

    def list_memories(self) -> list[dict[str, str]]:
        with closing(self._connect()) as connection, connection:
            rows = connection.execute(
                """
                SELECT id, content, category, created_at, updated_at
                FROM memories
                ORDER BY updated_at DESC
                """
            ).fetchall()
            return [dict(row) for row in rows]

    def create_memory(self, content: str, category: str) -> dict[str, str]:
        memory_id = str(uuid.uuid4())
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """
                INSERT INTO memories (id, content, category)
                VALUES (?, ?, ?)
                """,
                (memory_id, content, category),
            )
            row = connection.execute(
                """
                SELECT id, content, category, created_at, updated_at
                FROM memories WHERE id = ?
                """,
                (memory_id,),
            ).fetchone()
            return dict(row)

    def update_memory(
        self,
        memory_id: str,
        content: str,
        category: str,
    ) -> dict[str, str] | None:
        memory_id = self._memory_id(memory_id)
        with closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                UPDATE memories
                SET content = ?, category = ?,
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE id = ?
                """,
                (content, category, memory_id),
            )
            if not cursor.rowcount:
                return None
            row = connection.execute(
                """
                SELECT id, content, category, created_at, updated_at
                FROM memories WHERE id = ?
                """,
                (memory_id,),
            ).fetchone()
            return dict(row) if row else None

    def delete_memory(self, memory_id: str) -> bool:
        memory_id = self._memory_id(memory_id)
        with closing(self._connect()) as connection, connection:
            cursor = connection.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return cursor.rowcount > 0

    def delete_expired_conversations(self, retention_days: int) -> int:
        if not 1 <= retention_days <= 3650:
            raise ValueError("Conversation retention must be between 1 and 3650 days.")
        with closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                DELETE FROM conversations
                WHERE updated_at < strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)
                """,
                (f"-{retention_days} days",),
            )
            return cursor.rowcount
