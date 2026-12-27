"""GH Archive connector: partition-bounded Athena readers (silver_events & UNLOAD) and idempotent upsert."""

from __future__ import annotations

import gzip
import json
import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Iterable, Sequence

import psycopg

DEFAULT_SCAN_CUTOFF_BYTES = 250 * 1024 * 1024  # 250 MB hard cap per daily export


@dataclass(frozen=True)
class GitHubDailyRow:
    project_id: str
    repo_id: int
    date_day: date
    repo_name: str
    star_count: int = 0
    fork_count: int = 0
    code_event_count: int = 0
    issue_count: int = 0
    release_count: int = 0
    # Distinct actors excluding star-only accounts; None when the source cannot separate them.
    unique_contributors: int | None = None
    total_events: int = 0


def parse_s3_uri(s3_uri: str) -> tuple[str, str]:
    """Parse an s3://bucket/prefix URI into (bucket, prefix)."""
    if not s3_uri.startswith("s3://"):
        raise ValueError("S3 URI must start with s3://")
    remainder = s3_uri[len("s3://") :]
    if "/" in remainder:
        bucket, prefix = remainder.split("/", 1)
    else:
        bucket, prefix = remainder, ""
    bucket = bucket.strip()
    if not bucket:
        raise ValueError(f"Missing S3 bucket in URI: {s3_uri}")
    return bucket, prefix.lstrip("/")


def build_athena_export_sql(
    *,
    source_table: str,
    target_s3_prefix: str,
    date_day: date,
    repo_ids: Sequence[int],
) -> str:
    """Build a partition-pruned Athena UNLOAD SQL query targeting int_repo_daily_stats.

    Never reads mart_trending_repos (which truncates to top 100) and always bounds date_day.
    Omits the upstream unique_contributors column because it also counts accounts that only starred.
    """
    if not repo_ids:
        raise ValueError("repo_ids must not be empty")
    if not target_s3_prefix.startswith("s3://"):
        raise ValueError("target_s3_prefix must start with s3://")

    id_list = ", ".join(str(int(rid)) for rid in sorted(set(repo_ids)))
    day_str = date_day.isoformat()
    prefix = target_s3_prefix.rstrip("/") + f"/date_day={day_str}/"

    return (
        f"UNLOAD (\n"
        f"  SELECT repo_id, repo_name, date_day, star_count, fork_count,\n"
        f"         code_event_count, issue_count, release_count,\n"
        f"         total_events\n"
        f"  FROM {source_table}\n"
        f"  WHERE date_day = DATE '{day_str}'\n"
        f"    AND repo_id IN ({id_list})\n"
        f") TO '{prefix}'\n"
        f"WITH (format = 'JSON');"
    )


def build_silver_events_daily_sql(
    *,
    source_table: str,
    date_day: date,
    repo_ids: Sequence[int],
) -> str:
    """Build a partition-pruned daily aggregate query on gh_archive_silver.silver_events.

    Mirrors gh-archive-lakehouse's ephemeral int_repo_daily_stats.sql + get_event_category.sql
    so StackPulse reads the physical day(created_at)-partitioned Iceberg table read-only, except
    that unique_contributors skips WatchEvent: stars are hype and must not feed Adoption.
    """
    if not repo_ids:
        raise ValueError("repo_ids must not be empty")

    id_list = ", ".join(str(int(rid)) for rid in sorted(set(repo_ids)))
    day_str = date_day.isoformat()
    next_day_str = (date_day + timedelta(days=1)).isoformat()

    return (
        f"SELECT\n"
        f"  repo_id,\n"
        f"  max_by(repo_name, created_at) AS repo_name,\n"
        f"  DATE '{day_str}' AS date_day,\n"
        f"  count_if(event_type = 'WatchEvent') AS star_count,\n"
        f"  count_if(event_type = 'ForkEvent') AS fork_count,\n"
        f"  count_if(event_type IN (\n"
        f"    'PushEvent', 'PullRequestEvent', 'PullRequestReviewEvent',\n"
        f"    'PullRequestReviewCommentEvent', 'CommitCommentEvent'\n"
        f"  )) AS code_event_count,\n"
        f"  count_if(event_type IN ('IssuesEvent', 'IssueCommentEvent')) AS issue_count,\n"
        f"  count_if(event_type = 'ReleaseEvent') AS release_count,\n"
        f"  count(DISTINCT CASE WHEN event_type <> 'WatchEvent' THEN actor_id END) AS unique_contributors,\n"
        f"  count(*) AS total_events\n"
        f"FROM {source_table}\n"
        f"WHERE created_at >= TIMESTAMP '{day_str} 00:00:00'\n"
        f"  AND created_at < TIMESTAMP '{next_day_str} 00:00:00'\n"
        f"  AND repo_id IN ({id_list})\n"
        f"GROUP BY repo_id"
    )


def _build_preagg_daily_sql(
    *,
    source_table: str,
    date_day: date,
    repo_ids: Sequence[int],
) -> str:
    if not repo_ids:
        raise ValueError("repo_ids must not be empty")
    id_list = ", ".join(str(int(rid)) for rid in sorted(set(repo_ids)))
    day_str = date_day.isoformat()
    return (
        f"SELECT repo_id, repo_name, date_day, star_count, fork_count,\n"
        f"       code_event_count, issue_count, release_count,\n"
        f"       total_events\n"
        f"FROM {source_table}\n"
        f"WHERE date_day = DATE '{day_str}'\n"
        f"  AND repo_id IN ({id_list})"
    )


def _optional_int(value: Any) -> int | None:
    return None if value is None or value == "" else int(value)


def parse_athena_json_lines(
    raw_text: str,
    *,
    repo_id_to_project: dict[int, str],
) -> list[GitHubDailyRow]:
    """Parse newline-delimited JSON objects produced by Athena UNLOAD (format = 'JSON')."""
    rows: list[GitHubDailyRow] = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        if not isinstance(obj, dict) or "repo_id" not in obj or obj["repo_id"] is None:
            continue
        repo_id = int(obj["repo_id"])
        project_id = repo_id_to_project.get(repo_id)
        if project_id is None:
            continue
        raw_day = str(obj["date_day"])[:10]
        rows.append(
            GitHubDailyRow(
                project_id=project_id,
                repo_id=repo_id,
                date_day=date.fromisoformat(raw_day),
                repo_name=str(obj.get("repo_name") or ""),
                star_count=int(obj.get("star_count") or 0),
                fork_count=int(obj.get("fork_count") or 0),
                code_event_count=int(obj.get("code_event_count") or 0),
                issue_count=int(obj.get("issue_count") or 0),
                release_count=int(obj.get("release_count") or 0),
                unique_contributors=_optional_int(obj.get("unique_contributors")),
                total_events=int(obj.get("total_events") or 0),
            )
        )
    return rows


def parse_athena_query_results(
    result_set: dict[str, Any],
    *,
    repo_id_to_project: dict[int, str],
    header: list[str] | None = None,
) -> tuple[list[GitHubDailyRow], list[str]]:
    """Parse Athena GetQueryResults ResultSet payload into GitHubDailyRow entries."""
    raw_rows = result_set.get("Rows") or []
    if not raw_rows:
        return [], header or []

    col_names = header
    data_start = 0
    if col_names is None:
        col_names = [cell.get("VarCharValue", "") for cell in (raw_rows[0].get("Data") or [])]
        data_start = 1

    parsed: list[GitHubDailyRow] = []
    for raw_row in raw_rows[data_start:]:
        values = [cell.get("VarCharValue") for cell in (raw_row.get("Data") or [])]
        record = {col_names[i]: (values[i] if i < len(values) else None) for i in range(len(col_names))}
        rid_raw = record.get("repo_id")
        if rid_raw is None or not str(rid_raw).strip():
            continue
        repo_id = int(rid_raw)
        project_id = repo_id_to_project.get(repo_id)
        if project_id is None:
            continue
        raw_day = str(record.get("date_day") or "")[:10]
        if not raw_day:
            continue
        parsed.append(
            GitHubDailyRow(
                project_id=project_id,
                repo_id=repo_id,
                date_day=date.fromisoformat(raw_day),
                repo_name=str(record.get("repo_name") or ""),
                star_count=int(record.get("star_count") or 0),
                fork_count=int(record.get("fork_count") or 0),
                code_event_count=int(record.get("code_event_count") or 0),
                issue_count=int(record.get("issue_count") or 0),
                release_count=int(record.get("release_count") or 0),
                unique_contributors=_optional_int(record.get("unique_contributors")),
                total_events=int(record.get("total_events") or 0),
            )
        )
    return parsed, col_names


def load_github_repo_id_map(conn: psycopg.Connection) -> dict[int, str]:
    """Load numeric primary GitHub repo_id -> project_id mappings from stackpulse.project_sources."""
    mapping: dict[int, str] = {}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT project_id, external_id
            FROM stackpulse.project_sources
            WHERE source_type = 'github' AND is_primary = true
            """
        )
        for row in cur.fetchall():
            ext_id = str(row["external_id"]).strip()
            if ext_id.isdigit():
                mapping[int(ext_id)] = str(row["project_id"])
    return mapping


def _clear_s3_prefix(s3_client: Any, *, bucket: str, prefix: str) -> None:
    """Delete prior export objects under a single day prefix so Athena UNLOAD is idempotent on replay."""
    continuation_token: str | None = None
    while True:
        kwargs: dict[str, Any] = {"Bucket": bucket, "Prefix": prefix}
        if continuation_token:
            kwargs["ContinuationToken"] = continuation_token
        resp = s3_client.list_objects_v2(**kwargs)
        contents = resp.get("Contents") or []
        keys = [{"Key": obj["Key"]} for obj in contents if obj.get("Key")]
        if keys:
            s3_client.delete_objects(Bucket=bucket, Delete={"Objects": keys})
        if resp.get("IsTruncated"):
            continuation_token = resp.get("NextContinuationToken")
        else:
            break


def _read_s3_object_text(s3_client: Any, *, bucket: str, key: str) -> str:
    obj = s3_client.get_object(Bucket=bucket, Key=key)
    raw: bytes = obj["Body"].read()
    if key.endswith(".gz") or raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return raw.decode("utf-8")


def _wait_for_athena_query(
    athena_client: Any,
    *,
    query_execution_id: str,
    scan_cutoff_bytes: int,
    poll_interval_seconds: float,
    timeout_seconds: float,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    while True:
        exec_resp = athena_client.get_query_execution(QueryExecutionId=query_execution_id)
        execution: dict[str, Any] = exec_resp["QueryExecution"]
        state = execution["Status"]["State"]
        if state == "SUCCEEDED":
            stats = execution.get("Statistics") or {}
            scanned = int(stats.get("DataScannedInBytes") or 0)
            if scanned > scan_cutoff_bytes:
                raise RuntimeError(
                    f"Athena scan cutoff exceeded: {scanned} bytes > {scan_cutoff_bytes} bytes limit"
                )
            return execution
        if state in ("FAILED", "CANCELLED"):
            reason = execution["Status"].get("StateChangeReason", "unknown reason")
            raise RuntimeError(f"Athena query {query_execution_id} {state}: {reason}")
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Athena query {query_execution_id} timed out after {timeout_seconds}s")
        time.sleep(poll_interval_seconds)


def fetch_gh_archive_day_via_query_results(
    *,
    source_table: str,
    athena_database: str,
    athena_workgroup: str,
    date_day: date,
    repo_id_to_project: dict[int, str],
    source_mode: str = "auto",
    scan_cutoff_bytes: int = DEFAULT_SCAN_CUTOFF_BYTES,
    athena_client: Any = None,
    poll_interval_seconds: float = 2.0,
    timeout_seconds: float = 180.0,
) -> list[GitHubDailyRow]:
    """Query one UTC day via Athena GetQueryResults (works with enforced workgroups like gh-archive)."""
    if not repo_id_to_project:
        raise ValueError("repo_id_to_project must not be empty")

    if athena_client is None:
        import boto3  # lazy optional dependency (pip install -e ".[aws]")

        athena_client = boto3.client("athena")

    use_silver = source_mode == "silver_events" or (
        source_mode == "auto" and source_table.lower().endswith("silver_events")
    )
    sql = (
        build_silver_events_daily_sql(
            source_table=source_table,
            date_day=date_day,
            repo_ids=list(repo_id_to_project.keys()),
        )
        if use_silver
        else _build_preagg_daily_sql(
            source_table=source_table,
            date_day=date_day,
            repo_ids=list(repo_id_to_project.keys()),
        )
    )

    start_resp = athena_client.start_query_execution(
        QueryString=sql,
        QueryExecutionContext={"Database": athena_database},
        WorkGroup=athena_workgroup,
    )
    query_execution_id = start_resp["QueryExecutionId"]
    _wait_for_athena_query(
        athena_client,
        query_execution_id=query_execution_id,
        scan_cutoff_bytes=scan_cutoff_bytes,
        poll_interval_seconds=poll_interval_seconds,
        timeout_seconds=timeout_seconds,
    )

    rows: list[GitHubDailyRow] = []
    header: list[str] | None = None
    next_token: str | None = None
    while True:
        kwargs: dict[str, Any] = {"QueryExecutionId": query_execution_id, "MaxResults": 1000}
        if next_token:
            kwargs["NextToken"] = next_token
        resp = athena_client.get_query_results(**kwargs)
        batch, header = parse_athena_query_results(
            resp.get("ResultSet") or {},
            repo_id_to_project=repo_id_to_project,
            header=header,
        )
        rows.extend(batch)
        next_token = resp.get("NextToken")
        if not next_token:
            break
    return rows


def export_and_fetch_gh_archive_day(
    *,
    source_table: str,
    target_s3_prefix: str,
    athena_database: str,
    athena_workgroup: str,
    date_day: date,
    repo_id_to_project: dict[int, str],
    scan_cutoff_bytes: int = DEFAULT_SCAN_CUTOFF_BYTES,
    athena_client: Any = None,
    s3_client: Any = None,
    poll_interval_seconds: float = 2.0,
    timeout_seconds: float = 180.0,
) -> list[GitHubDailyRow]:
    """Run partition-bounded Athena UNLOAD for one UTC day, enforce scan cutoff, and parse S3 JSONL."""
    if not repo_id_to_project:
        raise ValueError("repo_id_to_project must not be empty")

    if athena_client is None or s3_client is None:
        import boto3  # lazy optional dependency (pip install -e ".[aws]")

        if athena_client is None:
            athena_client = boto3.client("athena")
        if s3_client is None:
            s3_client = boto3.client("s3")

    day_s3_uri = target_s3_prefix.rstrip("/") + f"/date_day={date_day.isoformat()}/"
    bucket, day_prefix = parse_s3_uri(day_s3_uri)

    _clear_s3_prefix(s3_client, bucket=bucket, prefix=day_prefix)

    sql = build_athena_export_sql(
        source_table=source_table,
        target_s3_prefix=target_s3_prefix,
        date_day=date_day,
        repo_ids=list(repo_id_to_project.keys()),
    )
    start_resp = athena_client.start_query_execution(
        QueryString=sql,
        QueryExecutionContext={"Database": athena_database},
        WorkGroup=athena_workgroup,
    )
    query_execution_id = start_resp["QueryExecutionId"]
    _wait_for_athena_query(
        athena_client,
        query_execution_id=query_execution_id,
        scan_cutoff_bytes=scan_cutoff_bytes,
        poll_interval_seconds=poll_interval_seconds,
        timeout_seconds=timeout_seconds,
    )

    rows: list[GitHubDailyRow] = []
    continuation_token: str | None = None
    while True:
        kwargs: dict[str, Any] = {"Bucket": bucket, "Prefix": day_prefix}
        if continuation_token:
            kwargs["ContinuationToken"] = continuation_token
        list_resp = s3_client.list_objects_v2(**kwargs)
        for obj in list_resp.get("Contents") or []:
            key = str(obj.get("Key") or "")
            if not key or key.endswith("/") or key.endswith(".metadata"):
                continue
            text = _read_s3_object_text(s3_client, bucket=bucket, key=key)
            rows.extend(parse_athena_json_lines(text, repo_id_to_project=repo_id_to_project))
        if list_resp.get("IsTruncated"):
            continuation_token = list_resp.get("NextContinuationToken")
        else:
            break

    return rows


def upsert_github_daily_metrics(
    conn: psycopg.Connection,
    rows: Iterable[GitHubDailyRow],
) -> int:
    """Idempotently upsert daily GitHub metrics into stackpulse.github_daily_metrics."""
    count = 0
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(
                """
                INSERT INTO stackpulse.github_daily_metrics (
                    project_id, repo_id, date_day, repo_name,
                    star_count, fork_count, code_event_count,
                    issue_count, release_count, unique_contributors,
                    total_events, synced_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (project_id, repo_id, date_day) DO UPDATE SET
                    repo_name = EXCLUDED.repo_name,
                    star_count = EXCLUDED.star_count,
                    fork_count = EXCLUDED.fork_count,
                    code_event_count = EXCLUDED.code_event_count,
                    issue_count = EXCLUDED.issue_count,
                    release_count = EXCLUDED.release_count,
                    unique_contributors = EXCLUDED.unique_contributors,
                    total_events = EXCLUDED.total_events,
                    synced_at = now()
                """,
                (
                    r.project_id,
                    r.repo_id,
                    r.date_day,
                    r.repo_name,
                    r.star_count,
                    r.fork_count,
                    r.code_event_count,
                    r.issue_count,
                    r.release_count,
                    r.unique_contributors,
                    r.total_events,
                ),
            )
            count += 1
    conn.commit()
    return count
