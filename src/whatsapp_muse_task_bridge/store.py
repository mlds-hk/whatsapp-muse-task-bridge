"""SQLite storage for messages, tasks, audit and small state.

One connection guarded by a lock; the bridge is a single process, so
this keeps claim operations trivially atomic without a server database.
Message bodies are only ever stored for allowlisted chats (enforced by
the core); discovery rows hold a chat id and an expiry, never content.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from typing import Any

from .models import InboundMessage

_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT NOT NULL UNIQUE,
    account_id TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    sender_id TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    timestamp REAL NOT NULL,
    mentions TEXT NOT NULL DEFAULT '[]',
    reply_to_id TEXT,
    reply_to_participant TEXT,
    media TEXT,
    from_me INTEGER NOT NULL DEFAULT 0,
    message_type TEXT NOT NULL DEFAULT 'chat',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_chat_time
    ON messages (chat_id, timestamp);

CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT NOT NULL UNIQUE,
    chat_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'claimed', 'completed', 'failed')),
    created_at REAL NOT NULL,
    claimed_at REAL,
    claimed_by TEXT,
    heartbeat_at REAL,
    completed_at REAL,
    reminder_sent_at REAL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_status_created
    ON tasks (status, created_at);

CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS discovered_chats (
    chat_id TEXT PRIMARY KEY,
    first_seen REAL NOT NULL,
    expires_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outbound (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id TEXT NOT NULL,
    message_id TEXT,
    kind TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_outbound_chat_time
    ON outbound (chat_id, created_at);
"""

# Outbound kinds that count against the agent-reply rate limit.
# System messages (ack / reminder) and observed from-me messages are
# recorded for reply detection but never consume the agent quota.
AGENT_REPLY_KINDS = ("text", "image", "file", "voice")
_AGENT_KIND_PLACEHOLDERS = ", ".join("?" for _ in AGENT_REPLY_KINDS)

_TASK_SELECT = """
SELECT t.*, m.sender_id AS sender_id, m.body AS body,
       m.timestamp AS message_timestamp, m.media AS media,
       m.mentions AS mentions, m.reply_to_id AS reply_to_id
FROM tasks t LEFT JOIN messages m ON m.message_id = t.message_id
"""


def _message_row(row: sqlite3.Row) -> dict[str, Any]:
    result = dict(row)
    result["mentions"] = json.loads(result.get("mentions") or "[]")
    result["media"] = json.loads(result["media"]) if result.get("media") else None
    result["from_me"] = bool(result.get("from_me"))
    return result


def _task_row(row: sqlite3.Row) -> dict[str, Any]:
    result = dict(row)
    if "mentions" in result:
        result["mentions"] = json.loads(result.get("mentions") or "[]")
    if "media" in result:
        result["media"] = (
            json.loads(result["media"]) if result.get("media") else None
        )
    return result


def _restrict_permissions(path: str) -> None:
    """Best-effort chmod 600; never crash startup over permissions."""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


class Store:
    def __init__(self, db_path: str) -> None:
        if db_path != ":memory:":
            directory = os.path.dirname(os.path.abspath(db_path))
            os.makedirs(directory, exist_ok=True)
            # Create the file owner-only from the start (no window at
            # the default umask), and tighten a pre-existing file.
            # Best-effort: if this fails, sqlite below reports the
            # real problem (e.g. path is a directory).
            try:
                fd = os.open(db_path, os.O_CREAT | os.O_RDWR, 0o600)
                os.close(fd)
            except OSError:
                pass
            _restrict_permissions(db_path)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            if db_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(_SCHEMA)
            self._conn.commit()
        if db_path != ":memory:":
            # The WAL sidecars hold the same message content.
            for suffix in ("", "-wal", "-shm"):
                _restrict_permissions(db_path + suffix)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------
    def add_message(self, message: InboundMessage, now: float | None = None) -> bool:
        """Insert a message; False when the message_id was already seen."""
        stamp = time.time() if now is None else now
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT OR IGNORE INTO messages
                    (message_id, account_id, chat_id, sender_id, body,
                     timestamp, mentions, reply_to_id, reply_to_participant,
                     media, from_me, message_type, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    message.message_id,
                    message.account_id,
                    message.chat_id,
                    message.sender_id,
                    message.body,
                    message.timestamp or stamp,
                    json.dumps(list(message.mentions)),
                    message.reply_to_id,
                    message.reply_to_participant,
                    json.dumps(message.media) if message.media else None,
                    1 if message.from_me else 0,
                    message.message_type,
                    stamp,
                ),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def get_message(self, message_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM messages WHERE message_id = ?", (message_id,)
            ).fetchone()
        return _message_row(row) if row else None

    def list_messages(self, chat_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Most recent messages in a chat, oldest first."""
        limit = max(1, min(int(limit), 500))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM messages WHERE chat_id = ?
                ORDER BY timestamp DESC, id DESC LIMIT ?
                """,
                (chat_id, limit),
            ).fetchall()
        return [_message_row(row) for row in reversed(rows)]

    def message_count(self) -> int:
        with self._lock:
            return int(
                self._conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            )

    # ------------------------------------------------------------------
    # Tasks
    # ------------------------------------------------------------------
    def create_task(
        self, message_id: str, chat_id: str, now: float | None = None
    ) -> dict[str, Any] | None:
        stamp = time.time() if now is None else now
        with self._lock:
            cursor = self._conn.execute(
                "INSERT OR IGNORE INTO tasks (message_id, chat_id, created_at) "
                "VALUES (?, ?, ?)",
                (message_id, chat_id, stamp),
            )
            self._conn.commit()
            if cursor.rowcount == 0:
                return None
            row = self._conn.execute(
                _TASK_SELECT + " WHERE t.id = ?", (cursor.lastrowid,)
            ).fetchone()
        return _task_row(row) if row else None

    def get_task(self, task_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                _TASK_SELECT + " WHERE t.id = ?", (task_id,)
            ).fetchone()
        return _task_row(row) if row else None

    def list_pending(self, limit: int = 50) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self._lock:
            rows = self._conn.execute(
                _TASK_SELECT
                + " WHERE t.status = 'pending' ORDER BY t.created_at, t.id LIMIT ?",
                (limit,),
            ).fetchall()
        return [_task_row(row) for row in rows]

    def claim_next(
        self, worker: str, now: float | None = None
    ) -> dict[str, Any] | None:
        """Atomically claim the oldest pending task."""
        stamp = time.time() if now is None else now
        with self._lock:
            row = self._conn.execute(
                """
                UPDATE tasks
                SET status = 'claimed', claimed_at = ?, claimed_by = ?,
                    heartbeat_at = ?, attempts = attempts + 1
                WHERE id = (
                    SELECT id FROM tasks WHERE status = 'pending'
                    ORDER BY created_at, id LIMIT 1
                ) AND status = 'pending'
                RETURNING id
                """,
                (stamp, worker, stamp),
            ).fetchone()
            self._conn.commit()
            if row is None:
                return None
            task = self._conn.execute(
                _TASK_SELECT + " WHERE t.id = ?", (row[0],)
            ).fetchone()
        return _task_row(task) if task else None

    def heartbeat(self, task_id: int, now: float | None = None) -> bool:
        stamp = time.time() if now is None else now
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE tasks SET heartbeat_at = ? "
                "WHERE id = ? AND status = 'claimed'",
                (stamp, task_id),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def handover(self, task_id: int) -> bool:
        """Return a claimed task to pending for another worker."""
        with self._lock:
            cursor = self._conn.execute(
                """
                UPDATE tasks SET status = 'pending', claimed_at = NULL,
                    claimed_by = NULL, heartbeat_at = NULL,
                    reminder_sent_at = NULL
                WHERE id = ? AND status = 'claimed'
                """,
                (task_id,),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def complete(self, task_id: int, now: float | None = None) -> bool:
        stamp = time.time() if now is None else now
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE tasks SET status = 'completed', completed_at = ? "
                "WHERE id = ? AND status IN ('pending', 'claimed')",
                (stamp, task_id),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def fail(
        self, task_id: int, error: str = "", now: float | None = None
    ) -> bool:
        stamp = time.time() if now is None else now
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE tasks SET status = 'failed', completed_at = ?, "
                "last_error = ? WHERE id = ? AND status IN ('pending', 'claimed')",
                (stamp, error[:500], task_id),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def requeue_stale_claimed(
        self, now: float, timeout_seconds: float
    ) -> list[dict[str, Any]]:
        """Claimed tasks with no heartbeat inside the timeout go pending."""
        cutoff = now - timeout_seconds
        with self._lock:
            rows = self._conn.execute(
                _TASK_SELECT
                + " WHERE t.status = 'claimed' "
                "AND COALESCE(t.heartbeat_at, t.claimed_at, t.created_at) < ?",
                (cutoff,),
            ).fetchall()
            if rows:
                self._conn.execute(
                    """
                    UPDATE tasks SET status = 'pending', claimed_at = NULL,
                        claimed_by = NULL, heartbeat_at = NULL,
                        reminder_sent_at = NULL
                    WHERE status = 'claimed'
                      AND COALESCE(heartbeat_at, claimed_at, created_at) < ?
                    """,
                    (cutoff,),
                )
                self._conn.commit()
        return [_task_row(row) for row in rows]

    def pending_due_reminder(
        self, now: float, after_seconds: float
    ) -> list[dict[str, Any]]:
        cutoff = now - after_seconds
        with self._lock:
            rows = self._conn.execute(
                _TASK_SELECT
                + " WHERE t.status = 'pending' AND t.reminder_sent_at IS NULL "
                "AND t.created_at < ? ORDER BY t.created_at, t.id",
                (cutoff,),
            ).fetchall()
        return [_task_row(row) for row in rows]

    def mark_reminder(self, task_id: int, now: float | None = None) -> bool:
        stamp = time.time() if now is None else now
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE tasks SET reminder_sent_at = ? "
                "WHERE id = ? AND status = 'pending' AND reminder_sent_at IS NULL",
                (stamp, task_id),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def task_counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(*) FROM tasks GROUP BY status"
            ).fetchall()
        counts = {"pending": 0, "claimed": 0, "completed": 0, "failed": 0}
        for status, count in rows:
            counts[str(status)] = int(count)
        return counts

    # ------------------------------------------------------------------
    # Outbound records (reply detection + rate limiting)
    # ------------------------------------------------------------------
    def record_outbound(
        self,
        chat_id: str,
        message_id: str | None,
        kind: str,
        now: float | None = None,
    ) -> None:
        stamp = time.time() if now is None else now
        with self._lock:
            self._conn.execute(
                "INSERT INTO outbound (chat_id, message_id, kind, created_at) "
                "VALUES (?, ?, ?, ?)",
                (chat_id, message_id, kind, stamp),
            )
            self._conn.commit()

    def is_outbound_message(self, message_id: str | None) -> bool:
        if not message_id:
            return False
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM outbound WHERE message_id = ? LIMIT 1",
                (message_id,),
            ).fetchone()
            if row:
                return True
            row = self._conn.execute(
                "SELECT 1 FROM messages WHERE message_id = ? AND from_me = 1 "
                "LIMIT 1",
                (message_id,),
            ).fetchone()
        return row is not None

    def reserve_outbound(
        self,
        chat_id: str,
        kind: str,
        now: float,
        limit_per_hour: int,
        min_interval_seconds: float,
    ) -> tuple[int | None, str | None]:
        """Atomically reserve one agent-reply slot before sending.

        The check and the insert happen under the store lock in one
        transaction, so concurrent replies cannot all pass the check
        and then overshoot the limit while their sends are in flight.
        The reservation row (message_id still NULL) counts against the
        limit immediately; finalise it with the gateway message id on
        success or release it on failure.

        Only AGENT_REPLY_KINDS count: ack / reminder / observed rows
        neither consume quota nor start the minimum interval.

        Returns (reservation_id, None) or (None, "interval"|"hourly").
        """
        with self._lock:
            if min_interval_seconds > 0:
                row = self._conn.execute(
                    "SELECT MAX(created_at) FROM outbound "
                    f"WHERE chat_id = ? AND kind IN ({_AGENT_KIND_PLACEHOLDERS})",
                    (chat_id, *AGENT_REPLY_KINDS),
                ).fetchone()
                last = float(row[0]) if row and row[0] is not None else None
                if last is not None and now - last < min_interval_seconds:
                    return None, "interval"
            count = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM outbound "
                    f"WHERE chat_id = ? AND kind IN ({_AGENT_KIND_PLACEHOLDERS}) "
                    "AND created_at >= ?",
                    (chat_id, *AGENT_REPLY_KINDS, now - 3600),
                ).fetchone()[0]
            )
            if count >= limit_per_hour:
                return None, "hourly"
            cursor = self._conn.execute(
                "INSERT INTO outbound (chat_id, message_id, kind, created_at) "
                "VALUES (?, NULL, ?, ?)",
                (chat_id, kind, now),
            )
            self._conn.commit()
            return int(cursor.lastrowid), None

    def finalize_outbound(
        self, reservation_id: int, message_id: str | None
    ) -> None:
        """Attach the gateway message id to a reserved slot."""
        with self._lock:
            self._conn.execute(
                "UPDATE outbound SET message_id = ? WHERE id = ?",
                (message_id, reservation_id),
            )
            self._conn.commit()

    def release_outbound(self, reservation_id: int) -> None:
        """Give a reserved slot back after a failed send."""
        with self._lock:
            self._conn.execute(
                "DELETE FROM outbound WHERE id = ?", (reservation_id,)
            )
            self._conn.commit()

    def outbound_count_since(self, chat_id: str, since: float) -> int:
        """Agent replies (incl. in-flight reservations) since a time."""
        with self._lock:
            return int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM outbound "
                    f"WHERE chat_id = ? AND kind IN ({_AGENT_KIND_PLACEHOLDERS}) "
                    "AND created_at >= ?",
                    (chat_id, *AGENT_REPLY_KINDS, since),
                ).fetchone()[0]
            )

    def last_outbound_at(self, chat_id: str) -> float | None:
        """Last agent reply / reservation time (ack etc. excluded)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT MAX(created_at) FROM outbound "
                f"WHERE chat_id = ? AND kind IN ({_AGENT_KIND_PLACEHOLDERS})",
                (chat_id, *AGENT_REPLY_KINDS),
            ).fetchone()
        return float(row[0]) if row and row[0] is not None else None

    # ------------------------------------------------------------------
    # Discovery, state, audit
    # ------------------------------------------------------------------
    def record_discovery(
        self, chat_id: str, now: float, ttl_seconds: float
    ) -> None:
        """Metadata only: chat id + expiry. Never message content."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO discovered_chats (chat_id, first_seen, expires_at)
                VALUES (?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET expires_at = excluded.expires_at
                """,
                (chat_id, now, now + ttl_seconds),
            )
            self._conn.commit()

    def list_discovered(self, now: float) -> list[dict[str, Any]]:
        with self._lock:
            self._conn.execute(
                "DELETE FROM discovered_chats WHERE expires_at <= ?", (now,)
            )
            self._conn.commit()
            rows = self._conn.execute(
                "SELECT chat_id, first_seen, expires_at FROM discovered_chats "
                "ORDER BY first_seen"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_state(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM state WHERE key = ?", (key,)
            ).fetchone()
        return str(row[0]) if row else default

    def set_state(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO state (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            self._conn.commit()

    def audit(
        self, actor: str, action: str, detail: dict[str, Any] | None = None,
        now: float | None = None,
    ) -> None:
        stamp = time.time() if now is None else now
        with self._lock:
            self._conn.execute(
                "INSERT INTO audit (ts, actor, action, detail) VALUES (?, ?, ?, ?)",
                (stamp, actor, action, json.dumps(detail or {})),
            )
            self._conn.commit()

    def list_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM audit ORDER BY id DESC LIMIT ?",
                (max(1, min(int(limit), 1000)),),
            ).fetchall()
        result = []
        for row in rows:
            entry = dict(row)
            entry["detail"] = json.loads(entry.get("detail") or "{}")
            result.append(entry)
        return result

    # ------------------------------------------------------------------
    # Retention
    # ------------------------------------------------------------------
    def cleanup(self, retention_days: int, now: float) -> dict[str, int]:
        cutoff = now - retention_days * 86400
        counts: dict[str, int] = {}
        with self._lock:
            counts["tasks"] = self._conn.execute(
                "DELETE FROM tasks WHERE status IN ('completed', 'failed') "
                "AND COALESCE(completed_at, created_at) < ?",
                (cutoff,),
            ).rowcount
            # Retention is by ingest time (created_at), never by the
            # sender-controlled message timestamp: a future-dated
            # message must still age out, and a backdated one must
            # not vanish the moment it arrives.
            counts["messages"] = self._conn.execute(
                """
                DELETE FROM messages WHERE created_at < ?
                  AND message_id NOT IN (
                      SELECT message_id FROM tasks
                      WHERE status IN ('pending', 'claimed')
                  )
                """,
                (cutoff,),
            ).rowcount
            counts["audit"] = self._conn.execute(
                "DELETE FROM audit WHERE ts < ?", (cutoff,)
            ).rowcount
            counts["outbound"] = self._conn.execute(
                "DELETE FROM outbound WHERE created_at < ?", (cutoff,)
            ).rowcount
            counts["discovered_chats"] = self._conn.execute(
                "DELETE FROM discovered_chats WHERE expires_at <= ?", (now,)
            ).rowcount
            self._conn.commit()
        return counts
