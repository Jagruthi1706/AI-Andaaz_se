"""SQLite persistence for asynchronous transcription jobs."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any
from uuid import uuid4


VALID_TRANSITIONS = {
    "pending": {"processing", "failed"},
    "processing": {"pending", "completed", "failed"},
    "completed": set(),
    "failed": {"pending"},
}


class JobNotFoundError(LookupError):
    pass


class InvalidJobTransitionError(ValueError):
    pass


class IdempotencyConflictError(ValueError):
    pass


@dataclass(frozen=True)
class TranscriptionJob:
    transcription_id: str
    s3_key: str
    language_hint: str
    status: str
    created_at: str
    updated_at: str
    error_code: str | None = None
    error_message: str | None = None
    transcript: dict[str, Any] | None = None


class TranscriptionJobRepository:
    def __init__(self, database_path: str | Path) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self):
        connection = self._connect()
        try:
            yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS transcription_jobs (
                    transcription_id TEXT PRIMARY KEY,
                    s3_key TEXT NOT NULL,
                    language_hint TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending', 'processing', 'completed', 'failed')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    error_code TEXT,
                    error_message TEXT,
                    transcript_json TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_transcription_jobs_status_created
                    ON transcription_jobs(status, created_at);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_transcription_per_source
                    ON transcription_jobs(s3_key, language_hint)
                    WHERE status IN ('pending', 'processing');
                CREATE TABLE IF NOT EXISTS transcription_idempotency_keys (
                    idempotency_key TEXT PRIMARY KEY,
                    request_fingerprint TEXT NOT NULL,
                    transcription_id TEXT NOT NULL REFERENCES transcription_jobs(transcription_id)
                );
                """
            )

    @staticmethod
    def _fingerprint(s3_key: str, language_hint: str) -> str:
        return json.dumps([s3_key, language_hint], separators=(",", ":"))

    def create_or_get_active(
        self, s3_key: str, language_hint: str = "auto", idempotency_key: str | None = None
    ) -> tuple[TranscriptionJob, bool]:
        """Create a pending job, or return the existing active/idempotent job.

        The boolean is true only when a new job row was created.
        """
        fingerprint = self._fingerprint(s3_key, language_hint)
        now = datetime.now(timezone.utc).isoformat()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            if idempotency_key:
                existing_key = connection.execute(
                    "SELECT request_fingerprint, transcription_id FROM transcription_idempotency_keys "
                    "WHERE idempotency_key = ?",
                    (idempotency_key,),
                ).fetchone()
                if existing_key:
                    if existing_key["request_fingerprint"] != fingerprint:
                        raise IdempotencyConflictError("Idempotency key was already used for a different request")
                    row = connection.execute(
                        "SELECT * FROM transcription_jobs WHERE transcription_id = ?",
                        (existing_key["transcription_id"],),
                    ).fetchone()
                    connection.commit()
                    return self._from_row(row), False

            active = connection.execute(
                "SELECT * FROM transcription_jobs WHERE s3_key = ? AND language_hint = ? "
                "AND status IN ('pending', 'processing') ORDER BY created_at LIMIT 1",
                (s3_key, language_hint),
            ).fetchone()
            created = active is None
            if active:
                transcription_id = active["transcription_id"]
            else:
                transcription_id = str(uuid4())
                connection.execute(
                    "INSERT INTO transcription_jobs "
                    "(transcription_id, s3_key, language_hint, status, created_at, updated_at) "
                    "VALUES (?, ?, ?, 'pending', ?, ?)",
                    (transcription_id, s3_key, language_hint, now, now),
                )
            if idempotency_key:
                connection.execute(
                    "INSERT INTO transcription_idempotency_keys "
                    "(idempotency_key, request_fingerprint, transcription_id) VALUES (?, ?, ?)",
                    (idempotency_key, fingerprint, transcription_id),
                )
            row = connection.execute(
                "SELECT * FROM transcription_jobs WHERE transcription_id = ?", (transcription_id,)
            ).fetchone()
            connection.commit()
            return self._from_row(row), created
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def get(self, transcription_id: str) -> TranscriptionJob | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM transcription_jobs WHERE transcription_id = ?", (transcription_id,)
            ).fetchone()
        return self._from_row(row) if row else None

    def get_active_for_source(self, s3_key: str) -> TranscriptionJob | None:
        """Return any active job for an object, regardless of its language hint."""
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM transcription_jobs WHERE s3_key = ? AND status IN ('pending','processing') "
                "ORDER BY created_at LIMIT 1",
                (s3_key,),
            ).fetchone()
        return self._from_row(row) if row else None

    def recover_interrupted_jobs(self) -> int:
        """Return jobs left processing by a prior process to the pending queue."""
        now = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "UPDATE transcription_jobs SET status = 'pending', updated_at = ?, "
                "error_code = NULL, error_message = NULL WHERE status = 'processing'",
                (now,),
            )
            connection.commit()
            return cursor.rowcount

    def claim_next_pending(self) -> TranscriptionJob | None:
        """Atomically claim the oldest pending job for one worker."""
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT transcription_id FROM transcription_jobs "
                "WHERE status = 'pending' ORDER BY created_at, transcription_id LIMIT 1"
            ).fetchone()
            if row is None:
                connection.commit()
                return None
            now = datetime.now(timezone.utc).isoformat()
            cursor = connection.execute(
                "UPDATE transcription_jobs SET status = 'processing', updated_at = ?, "
                "error_code = NULL, error_message = NULL "
                "WHERE transcription_id = ? AND status = 'pending'",
                (now, row["transcription_id"]),
            )
            if cursor.rowcount != 1:
                connection.commit()
                return None
            claimed = connection.execute(
                "SELECT * FROM transcription_jobs WHERE transcription_id = ?",
                (row["transcription_id"],),
            ).fetchone()
            connection.commit()
            return self._from_row(claimed)
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def transition(
        self,
        transcription_id: str,
        new_status: str,
        *,
        error_code: str | None = None,
        error_message: str | None = None,
        transcript: dict[str, Any] | None = None,
    ) -> TranscriptionJob:
        if new_status not in VALID_TRANSITIONS:
            raise InvalidJobTransitionError(f"Unknown transcription status: {new_status}")
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM transcription_jobs WHERE transcription_id = ?", (transcription_id,)
            ).fetchone()
            if row is None:
                raise JobNotFoundError(transcription_id)
            old_status = row["status"]
            if new_status not in VALID_TRANSITIONS[old_status]:
                raise InvalidJobTransitionError(f"Cannot transition {old_status} to {new_status}")
            now = datetime.now(timezone.utc).isoformat()
            transcript_json = json.dumps(transcript, ensure_ascii=False) if transcript is not None else row["transcript_json"]
            connection.execute(
                "UPDATE transcription_jobs SET status = ?, updated_at = ?, error_code = ?, "
                "error_message = ?, transcript_json = ? WHERE transcription_id = ?",
                (
                    new_status,
                    now,
                    error_code if new_status == "failed" else None,
                    error_message if new_status == "failed" else None,
                    transcript_json,
                    transcription_id,
                ),
            )
            updated = connection.execute(
                "SELECT * FROM transcription_jobs WHERE transcription_id = ?", (transcription_id,)
            ).fetchone()
            connection.commit()
            return self._from_row(updated)
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _from_row(row: sqlite3.Row) -> TranscriptionJob:
        return TranscriptionJob(
            transcription_id=row["transcription_id"],
            s3_key=row["s3_key"],
            language_hint=row["language_hint"],
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            error_code=row["error_code"],
            error_message=row["error_message"],
            transcript=json.loads(row["transcript_json"]) if row["transcript_json"] else None,
        )
