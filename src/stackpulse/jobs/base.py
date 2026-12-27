"""Shared job execution wrapper with watermark tracking and structured JSON logs."""

from __future__ import annotations

import json
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from types import TracebackType
from typing import Iterator

import httpx
import psycopg

from stackpulse.db import mark_job_finished, mark_job_started


def log_event(event: str, **fields: object) -> None:
    payload = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, **fields}
    print(json.dumps(payload, default=str), file=sys.stderr, flush=True)


def describe_http_error(exc: httpx.HTTPError) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    return type(exc).__name__


@contextmanager
def collect_failure(failures: list[Exception]) -> Iterator[None]:
    """Let later steps run after one fails; the caller must raise if anything was collected."""
    try:
        yield
    except Exception as exc:
        failures.append(exc)


@dataclass
class JobRunState:
    rows_processed: int = 0
    cursor_time: datetime | None = None
    cursor_key: str | None = None


class JobRunner:
    """Context manager that records job start/success/failure in stackpulse.ingestion_watermarks."""

    def __init__(self, conn: psycopg.Connection, job_name: str) -> None:
        self._conn = conn
        self._job_name = job_name
        self.state = JobRunState()

    def __enter__(self) -> JobRunState:
        mark_job_started(self._conn, self._job_name)
        log_event("job_started", job_name=self._job_name)
        return self.state

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if exc_type is None:
            mark_job_finished(
                self._conn,
                self._job_name,
                status="ok",
                rows_processed=self.state.rows_processed,
                cursor_time=self.state.cursor_time,
                cursor_key=self.state.cursor_key,
            )
            log_event(
                "job_finished",
                job_name=self._job_name,
                status="ok",
                rows_processed=self.state.rows_processed,
            )
        else:
            err = f"{exc_type.__name__}: {exc_val}"
            self._conn.rollback()
            mark_job_finished(
                self._conn,
                self._job_name,
                status="failed",
                rows_processed=self.state.rows_processed,
                last_error=err[:500],
            )
            log_event("job_failed", job_name=self._job_name, error=err)
