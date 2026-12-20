"""SQLite persistence for recipes, original media assets, and recipe jobs.

Tables share the existing transcription database file. Initialization only adds
new tables/indexes and does not alter or delete existing transcription rows.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any
from uuid import uuid4


_UNSET = object()


class RecipeNotFoundError(LookupError):
    pass


class RecipeAssetConflictError(ValueError):
    pass


class ActiveRecipeJobConflictError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RecipeRepository:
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
                CREATE TABLE IF NOT EXISTS recipes (
                    recipe_id TEXT PRIMARY KEY,
                    recipe_name TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    processing_status TEXT NOT NULL DEFAULT 'not_started'
                        CHECK(processing_status IN ('not_started','pending','processing','completed','partially_completed','failed')),
                    generated_recipe_json TEXT,
                    evidence_json TEXT NOT NULL DEFAULT '[]',
                    archived_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_recipes_updated ON recipes(updated_at DESC);
                CREATE TABLE IF NOT EXISTS media_assets (
                    sample_id TEXT PRIMARY KEY,
                    recipe_id TEXT NOT NULL REFERENCES recipes(recipe_id),
                    media_type TEXT NOT NULL CHECK(media_type IN ('audio','video','image')),
                    original_filename TEXT NOT NULL,
                    content_type TEXT NOT NULL,
                    object_key TEXT NOT NULL UNIQUE,
                    size_bytes INTEGER NOT NULL CHECK(size_bytes > 0),
                    uploaded_at TEXT NOT NULL,
                    integrity_status TEXT NOT NULL DEFAULT 'unverified',
                    processing_status TEXT NOT NULL DEFAULT 'pending',
                    error_code TEXT,
                    error_message TEXT,
                    processing_metadata_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS idx_media_assets_recipe ON media_assets(recipe_id, uploaded_at);
                CREATE TABLE IF NOT EXISTS recipe_processing_jobs (
                    job_id TEXT PRIMARY KEY,
                    recipe_id TEXT NOT NULL REFERENCES recipes(recipe_id),
                    status TEXT NOT NULL CHECK(status IN ('pending','processing','completed','partially_completed','failed')),
                    stage TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    error_code TEXT,
                    error_message TEXT,
                    result_json TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_recipe_jobs_status_created
                    ON recipe_processing_jobs(status, created_at);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_recipe_jobs_one_active
                    ON recipe_processing_jobs(recipe_id) WHERE status IN ('pending','processing');
                """
            )

    def create_recipe(self, recipe_name: str | None = None) -> dict[str, Any]:
        recipe_id, now = str(uuid4()), _now()
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO recipes(recipe_id, recipe_name, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (recipe_id, recipe_name, now, now),
            )
            return self.get_recipe(recipe_id, connection=connection)

    def list_recipes(self, *, include_archived: bool = False) -> list[dict[str, Any]]:
        with self._connection() as connection:
            query = "SELECT recipe_id FROM recipes"
            if not include_archived:
                query += " WHERE archived_at IS NULL"
            query += " ORDER BY updated_at DESC, recipe_id"
            return [self.get_recipe(row[0], connection=connection) for row in connection.execute(query)]

    def get_recipe(self, recipe_id: str, *, connection: sqlite3.Connection | None = None) -> dict[str, Any] | None:
        if connection is None:
            with self._connection() as owned:
                return self.get_recipe(recipe_id, connection=owned)
        row = connection.execute("SELECT * FROM recipes WHERE recipe_id = ?", (recipe_id,)).fetchone()
        if row is None:
            return None
        assets = connection.execute(
            "SELECT * FROM media_assets WHERE recipe_id = ? ORDER BY uploaded_at, sample_id", (recipe_id,)
        ).fetchall()
        latest_job = connection.execute(
            "SELECT * FROM recipe_processing_jobs WHERE recipe_id = ? ORDER BY created_at DESC LIMIT 1",
            (recipe_id,),
        ).fetchone()
        result = json.loads(latest_job["result_json"]) if latest_job and latest_job["result_json"] else {}
        result_is_terminal = bool(latest_job and latest_job["status"] in {"completed", "partially_completed", "failed"})
        generated_recipe = result.get("generated_recipe") if result_is_terminal and isinstance(result, dict) else None
        evidence = result.get("evidence", []) if result_is_terminal and isinstance(result, dict) else []
        return {
            "recipe_id": row["recipe_id"],
            "recipe_name": row["recipe_name"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "processing_status": row["processing_status"],
            "generated_recipe": generated_recipe if result_is_terminal else (json.loads(row["generated_recipe_json"]) if row["generated_recipe_json"] else None),
            "evidence": evidence if result_is_terminal else json.loads(row["evidence_json"] or "[]"),
            "archived": row["archived_at"] is not None,
            "media_assets": [self._asset_dict(asset) for asset in assets],
        }

    def update_recipe(self, recipe_id: str, recipe_name: str | None) -> dict[str, Any]:
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE recipes SET recipe_name = ?, updated_at = ? WHERE recipe_id = ? AND archived_at IS NULL",
                (recipe_name, _now(), recipe_id),
            )
            if not cursor.rowcount:
                raise RecipeNotFoundError(recipe_id)
            return self.get_recipe(recipe_id, connection=connection)

    def archive_recipe(self, recipe_id: str) -> None:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT archived_at FROM recipes WHERE recipe_id = ?", (recipe_id,)).fetchone()
            if row is None:
                raise RecipeNotFoundError(recipe_id)
            now = _now()
            connection.execute(
                "UPDATE recipes SET archived_at = COALESCE(archived_at, ?), updated_at = ? WHERE recipe_id = ?",
                (now, now, recipe_id),
            )
            connection.commit()

    def register_asset(
        self,
        recipe_id: str,
        *,
        media_type: str,
        original_filename: str,
        content_type: str,
        object_key: str,
        size_bytes: int,
    ) -> dict[str, Any]:
        sample_id, now = str(uuid4()), _now()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            recipe = connection.execute(
                "SELECT 1 FROM recipes WHERE recipe_id = ? AND archived_at IS NULL", (recipe_id,)
            ).fetchone()
            if recipe is None:
                raise RecipeNotFoundError(recipe_id)
            try:
                connection.execute(
                    "INSERT INTO media_assets(sample_id, recipe_id, media_type, original_filename, content_type, "
                    "object_key, size_bytes, uploaded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (sample_id, recipe_id, media_type, original_filename, content_type, object_key, size_bytes, now),
                )
            except sqlite3.IntegrityError as exc:
                raise RecipeAssetConflictError("Media object is already registered") from exc
            connection.execute("UPDATE recipes SET updated_at = ? WHERE recipe_id = ?", (now, recipe_id))
            row = connection.execute("SELECT * FROM media_assets WHERE sample_id = ?", (sample_id,)).fetchone()
            connection.commit()
            return self._asset_dict(row)

    def list_assets(self, recipe_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            if connection.execute("SELECT 1 FROM recipes WHERE recipe_id = ?", (recipe_id,)).fetchone() is None:
                raise RecipeNotFoundError(recipe_id)
            rows = connection.execute(
                "SELECT * FROM media_assets WHERE recipe_id = ? ORDER BY uploaded_at, sample_id", (recipe_id,)
            ).fetchall()
            return [self._asset_dict(row) for row in rows]

    def get_asset(self, sample_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM media_assets WHERE sample_id = ?", (sample_id,)).fetchone()
            return self._asset_dict(row) if row else None

    def update_asset(
        self,
        sample_id: str,
        *,
        integrity_status: str | None = None,
        processing_status: str | None = None,
        error_code: str | None | object = _UNSET,
        error_message: str | None | object = _UNSET,
        processing_metadata: dict[str, Any] | None = None,
    ) -> None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT processing_metadata_json, error_code, error_message "
                "FROM media_assets WHERE sample_id = ?", (sample_id,)
            ).fetchone()
            if row is None:
                raise KeyError(sample_id)
            metadata = json.loads(row["processing_metadata_json"] or "{}")
            if processing_metadata is not None:
                metadata.update(processing_metadata)
            persisted_error_code = row["error_code"] if error_code is _UNSET else error_code
            persisted_error_message = row["error_message"] if error_message is _UNSET else error_message
            connection.execute(
                "UPDATE media_assets SET integrity_status = COALESCE(?, integrity_status), "
                "processing_status = COALESCE(?, processing_status), error_code = ?, error_message = ?, "
                "processing_metadata_json = ? WHERE sample_id = ?",
                (
                    integrity_status,
                    processing_status,
                    persisted_error_code,
                    persisted_error_message,
                    json.dumps(metadata, ensure_ascii=False),
                    sample_id,
                ),
            )

    def create_or_get_processing_job(self, recipe_id: str) -> tuple[dict[str, Any], bool]:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            recipe = connection.execute(
                "SELECT 1 FROM recipes WHERE recipe_id = ? AND archived_at IS NULL", (recipe_id,)
            ).fetchone()
            if recipe is None:
                raise RecipeNotFoundError(recipe_id)
            active = connection.execute(
                "SELECT * FROM recipe_processing_jobs WHERE recipe_id = ? AND status IN ('pending','processing')",
                (recipe_id,),
            ).fetchone()
            if active:
                connection.commit()
                return self._job_dict(active), False
            job_id, now = str(uuid4()), _now()
            connection.execute(
                "INSERT INTO recipe_processing_jobs(job_id, recipe_id, status, stage, created_at, updated_at) "
                "VALUES (?, ?, 'pending', 'queued', ?, ?)", (job_id, recipe_id, now, now)
            )
            connection.execute(
                "UPDATE recipes SET processing_status = 'pending', updated_at = ? WHERE recipe_id = ?",
                (now, recipe_id),
            )
            row = connection.execute("SELECT * FROM recipe_processing_jobs WHERE job_id = ?", (job_id,)).fetchone()
            connection.commit()
            return self._job_dict(row), True

    def claim_next_processing_job(self) -> dict[str, Any] | None:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT job_id, recipe_id FROM recipe_processing_jobs WHERE status = 'pending' "
                "ORDER BY created_at, job_id LIMIT 1"
            ).fetchone()
            if row is None:
                connection.commit()
                return None
            now = _now()
            cursor = connection.execute(
                "UPDATE recipe_processing_jobs SET status = 'processing', stage = 'starting', updated_at = ? "
                "WHERE job_id = ? AND status = 'pending'", (now, row["job_id"])
            )
            if cursor.rowcount != 1:
                connection.commit()
                return None
            connection.execute(
                "UPDATE recipes SET processing_status = 'processing', updated_at = ? WHERE recipe_id = ?",
                (now, row["recipe_id"]),
            )
            claimed = connection.execute("SELECT * FROM recipe_processing_jobs WHERE job_id = ?", (row["job_id"],)).fetchone()
            connection.commit()
            return self._job_dict(claimed)
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def recover_interrupted_jobs(self) -> int:
        now = _now()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                "SELECT recipe_id FROM recipe_processing_jobs WHERE status = 'processing'"
            ).fetchall()
            cursor = connection.execute(
                "UPDATE recipe_processing_jobs SET status = 'pending', stage = 'recovered_after_restart', "
                "updated_at = ?, error_code = NULL, error_message = NULL WHERE status = 'processing'",
                (now,),
            )
            for row in rows:
                connection.execute(
                    "UPDATE recipes SET processing_status = 'pending', updated_at = ? WHERE recipe_id = ?",
                    (now, row["recipe_id"]),
                )
            connection.commit()
            return cursor.rowcount

    def update_processing_job(
        self,
        job_id: str,
        *,
        status: str,
        stage: str,
        result: dict[str, Any] | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> dict[str, Any]:
        if status not in {"pending", "processing", "completed", "partially_completed", "failed"}:
            raise ValueError("Unknown recipe processing status")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            job = connection.execute("SELECT recipe_id FROM recipe_processing_jobs WHERE job_id = ?", (job_id,)).fetchone()
            if job is None:
                raise KeyError(job_id)
            now = _now()
            result_json = json.dumps(result, ensure_ascii=False) if result is not None else None
            connection.execute(
                "UPDATE recipe_processing_jobs SET status = ?, stage = ?, updated_at = ?, error_code = ?, "
                "error_message = ?, result_json = COALESCE(?, result_json) WHERE job_id = ?",
                (status, stage, now, error_code, error_message, result_json, job_id),
            )
            if result is not None and status in {"completed", "partially_completed", "failed"}:
                generated_json = (
                    json.dumps(result.get("generated_recipe"), ensure_ascii=False)
                    if result.get("generated_recipe") is not None else None
                )
                evidence_json = json.dumps(result.get("evidence", []), ensure_ascii=False)
                connection.execute(
                    "UPDATE recipes SET processing_status = ?, updated_at = ?, generated_recipe_json = ?, "
                    "evidence_json = ? WHERE recipe_id = ?",
                    (status, now, generated_json, evidence_json, job["recipe_id"]),
                )
            else:
                connection.execute(
                    "UPDATE recipes SET processing_status = ?, updated_at = ? WHERE recipe_id = ?",
                    (status, now, job["recipe_id"]),
                )
            updated = connection.execute("SELECT * FROM recipe_processing_jobs WHERE job_id = ?", (job_id,)).fetchone()
            connection.commit()
            return self._job_dict(updated)

    def get_processing_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM recipe_processing_jobs WHERE job_id = ?", (job_id,)).fetchone()
            return self._job_dict(row) if row else None

    @staticmethod
    def _asset_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "sample_id": row["sample_id"],
            "recipe_id": row["recipe_id"],
            "media_type": row["media_type"],
            "original_filename": row["original_filename"],
            "content_type": row["content_type"],
            "object_key": row["object_key"],
            "size_bytes": row["size_bytes"],
            "uploaded_at": row["uploaded_at"],
            "integrity_status": row["integrity_status"],
            "processing_status": row["processing_status"],
            "error_code": row["error_code"],
            "error_message": row["error_message"],
            "processing_metadata": json.loads(row["processing_metadata_json"] or "{}"),
        }

    @staticmethod
    def _job_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "job_id": row["job_id"],
            "recipe_id": row["recipe_id"],
            "status": row["status"],
            "stage": row["stage"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "error_code": row["error_code"],
            "error_message": row["error_message"],
            "result": json.loads(row["result_json"]) if row["result_json"] else None,
        }
