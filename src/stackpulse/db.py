"""PostgreSQL connection, schema migration, and watermark helpers."""

from __future__ import annotations

import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import psycopg
from psycopg.rows import dict_row

DEFAULT_SCHEMA_PATH = Path(__file__).resolve().parents[2] / "db" / "schema.sql"


def get_database_url() -> str:
    url = os.environ.get("STACKPULSE_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("STACKPULSE_DATABASE_URL (or DATABASE_URL) environment variable is required")
    return url


@contextmanager
def connect(dsn: str | None = None) -> Iterator[psycopg.Connection]:
    conn_dsn = dsn or get_database_url()
    with psycopg.connect(conn_dsn, row_factory=dict_row) as conn:
        yield conn


def apply_schema(conn: psycopg.Connection, schema_path: Path = DEFAULT_SCHEMA_PATH) -> None:
    """Apply db/schema.sql idempotently."""
    sql = schema_path.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()


def get_watermark(conn: psycopg.Connection, job_name: str) -> dict | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT job_name, cursor_time, cursor_key, last_run_started_at,
                   last_run_ended_at, last_status, rows_processed, last_error, updated_at
            FROM stackpulse.ingestion_watermarks
            WHERE job_name = %s
            """,
            (job_name,),
        )
        return cur.fetchone()


def mark_job_started(conn: psycopg.Connection, job_name: str) -> None:
    now = datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO stackpulse.ingestion_watermarks (
                job_name, last_run_started_at, last_status, last_error, updated_at
            ) VALUES (%s, %s, 'running', NULL, %s)
            ON CONFLICT (job_name) DO UPDATE SET
                last_run_started_at = EXCLUDED.last_run_started_at,
                last_status = 'running',
                last_error = NULL,
                updated_at = EXCLUDED.updated_at
            """,
            (job_name, now, now),
        )
    conn.commit()


def mark_job_finished(
    conn: psycopg.Connection,
    job_name: str,
    *,
    status: str,
    rows_processed: int = 0,
    cursor_time: datetime | None = None,
    cursor_key: str | None = None,
    last_error: str | None = None,
) -> None:
    now = datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO stackpulse.ingestion_watermarks (
                job_name, cursor_time, cursor_key, last_run_ended_at,
                last_status, rows_processed, last_error, updated_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (job_name) DO UPDATE SET
                cursor_time = COALESCE(EXCLUDED.cursor_time, stackpulse.ingestion_watermarks.cursor_time),
                cursor_key = COALESCE(EXCLUDED.cursor_key, stackpulse.ingestion_watermarks.cursor_key),
                last_run_ended_at = EXCLUDED.last_run_ended_at,
                last_status = EXCLUDED.last_status,
                rows_processed = EXCLUDED.rows_processed,
                last_error = EXCLUDED.last_error,
                updated_at = EXCLUDED.updated_at
            """,
            (job_name, cursor_time, cursor_key, now, status, rows_processed, last_error, now),
        )
    conn.commit()
