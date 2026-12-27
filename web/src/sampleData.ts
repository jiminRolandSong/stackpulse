import type { ComparePayload, PipelineStatusPayload, ProjectPoint, ProjectTimeseriesPayload, RangeKey } from './types';

/**
 * Deterministic preview snapshot used ONLY when no live StackPulse FastAPI backend
 * is reachable (e.g., offline static preview). The UI always labels this mode explicitly.
 */
export const PREVIEW_PROJECTS: ProjectPoint[] = [
  { project_id: 'duckdb', display_name: 'DuckDB', category: 'olap', hype_score: 94.2, adoption_score: 91.5, quadrant: 'breakout', scorecard_score: 8.6, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'clickhouse', display_name: 'ClickHouse', category: 'olap', hype_score: 76.4, adoption_score: 88.2, quadrant: 'breakout', scorecard_score: 8.9, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'apache-iceberg', display_name: 'Apache Iceberg', category: 'lakehouse', hype_score: 89.1, adoption_score: 84.7, quadrant: 'breakout', scorecard_score: 8.4, open_advisories: 0, dq_status: 'warn' },
  { project_id: 'delta-lake', display_name: 'Delta Lake', category: 'lakehouse', hype_score: 62.0, adoption_score: 79.3, quadrant: 'breakout', scorecard_score: 7.9, open_advisories: 1, dq_status: 'ok' },
  { project_id: 'polars', display_name: 'Polars', category: 'olap', hype_score: 81.5, adoption_score: 86.0, quadrant: 'breakout', scorecard_score: 8.1, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'apache-datafusion', display_name: 'Apache DataFusion', category: 'olap', hype_score: 71.0, adoption_score: 75.8, quadrant: 'breakout', scorecard_score: 8.3, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'postgresql', display_name: 'PostgreSQL', category: 'db', hype_score: 46.2, adoption_score: 96.4, quadrant: 'quiet_workhorse', scorecard_score: 9.2, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'cloudnative-pg', display_name: 'CloudNativePG', category: 'db', hype_score: 54.8, adoption_score: 78.9, quadrant: 'breakout', scorecard_score: 8.7, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'pgvector', display_name: 'pgvector', category: 'db', hype_score: 68.3, adoption_score: 82.4, quadrant: 'breakout', scorecard_score: 7.8, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'apache-kafka', display_name: 'Apache Kafka', category: 'streaming', hype_score: 41.5, adoption_score: 90.1, quadrant: 'quiet_workhorse', scorecard_score: 8.8, open_advisories: 1, dq_status: 'ok' },
  { project_id: 'redpanda', display_name: 'Redpanda', category: 'streaming', hype_score: 58.6, adoption_score: 64.2, quadrant: 'breakout', scorecard_score: 7.6, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'dbt-core', display_name: 'dbt Core', category: 'orchestration', hype_score: 48.0, adoption_score: 85.4, quadrant: 'quiet_workhorse', scorecard_score: 8.2, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'sqlmesh', display_name: 'SQLMesh', category: 'orchestration', hype_score: 74.2, adoption_score: 57.6, quadrant: 'breakout', scorecard_score: 7.4, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'dlt', display_name: 'dlt (data load tool)', category: 'orchestration', hype_score: 66.8, adoption_score: 69.5, quadrant: 'breakout', scorecard_score: 7.5, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'lancedb', display_name: 'LanceDB', category: 'ai-infra', hype_score: 79.0, adoption_score: 44.3, quadrant: 'hype_heavy', scorecard_score: 7.1, open_advisories: 0, dq_status: 'warn' },
  { project_id: 'qdrant', display_name: 'Qdrant', category: 'ai-infra', hype_score: 64.5, adoption_score: 73.1, quadrant: 'breakout', scorecard_score: 8.0, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'vllm', display_name: 'vLLM', category: 'ai-infra', hype_score: 91.4, adoption_score: 89.2, quadrant: 'breakout', scorecard_score: 7.7, open_advisories: 2, dq_status: 'ok' },
  { project_id: 'openobserve', display_name: 'OpenObserve', category: 'observability', hype_score: 69.5, adoption_score: 42.0, quadrant: 'hype_heavy', scorecard_score: 6.9, open_advisories: 0, dq_status: 'degraded' },
  { project_id: 'opentelemetry-collector', display_name: 'OpenTelemetry Collector', category: 'observability', hype_score: 44.0, adoption_score: 93.0, quadrant: 'quiet_workhorse', scorecard_score: 9.0, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'apache-arrow', display_name: 'Apache Arrow', category: 'lakehouse', hype_score: 36.8, adoption_score: 94.8, quadrant: 'quiet_workhorse', scorecard_score: 8.9, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'trino', display_name: 'Trino', category: 'olap', hype_score: 38.4, adoption_score: 74.0, quadrant: 'quiet_workhorse', scorecard_score: 8.4, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'risingwave', display_name: 'RisingWave', category: 'streaming', hype_score: 52.1, adoption_score: 41.2, quadrant: 'hype_heavy', scorecard_score: 7.3, open_advisories: 0, dq_status: 'inconclusive' },
  { project_id: 'kestra', display_name: 'Kestra', category: 'orchestration', hype_score: 61.3, adoption_score: 47.9, quadrant: 'hype_heavy', scorecard_score: 7.6, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'apache-paimon', display_name: 'Apache Paimon', category: 'lakehouse', hype_score: 31.0, adoption_score: 38.5, quadrant: 'emerging', scorecard_score: 7.8, open_advisories: 0, dq_status: 'inconclusive' },
];

function buildSeries(projectId: string, range: RangeKey): ProjectTimeseriesPayload {
  const meta = PREVIEW_PROJECTS.find((p) => p.project_id === projectId) ?? PREVIEW_PROJECTS[0];
  const days = range === '7d' ? 7 : range === '90d' ? 30 : 14;
  const seedHash = projectId.split('').reduce((acc, ch) => acc + ch.charCodeAt(0), 0);
  const baseStars = 20 + (seedHash % 75);
  const baseDl = 40_000 + (seedHash % 180) * 1500;
  const baseMentions = 8 + (seedHash % 24);

  const today = new Date();
  const github = [];
  const packages = [];
  const social = [];

  for (let i = days - 1; i >= 0; i--) {
    const d = new Date(today);
    d.setUTCDate(today.getUTCDate() - i);
    const iso = d.toISOString().slice(0, 10);
    const wave = Math.sin((days - i + seedHash) * 0.55);
    const trend = (days - i) * 1.4;

    github.push({
      date_day: iso,
      star_count: Math.max(4, Math.round(baseStars + trend + wave * 12)),
      fork_count: Math.max(1, Math.round(baseStars * 0.18 + wave * 3)),
      code_event_count: Math.max(10, Math.round(baseStars * 1.6 + wave * 20)),
      issue_count: Math.max(2, Math.round(baseStars * 0.4 + wave * 5)),
      release_count: i % 6 === 0 ? 1 : 0,
      unique_contributors: Math.max(5, Math.round(18 + (seedHash % 35) + wave * 5)),
    });

    packages.push({
      date_day: iso,
      registry: meta.category === 'streaming' || meta.category === 'observability' ? 'dockerhub' : 'pypi',
      package_name: meta.project_id,
      downloads_daily: Math.max(1000, Math.round(baseDl + trend * 900 + wave * 12000)),
      downloads_total: null,
    });

    social.push({
      date_day: iso,
      source: 'bluesky',
      mentions: Math.max(1, Math.round(baseMentions + trend * 0.5 + wave * 6)),
    });
  }

  return {
    project: {
      project_id: meta.project_id,
      display_name: meta.display_name,
      category: meta.category,
    },
    range,
    github,
    packages,
    social,
    data_quality: [
      {
        window_date: today.toISOString().slice(0, 10),
        source: 'gh_archive',
        metric_name: 'daily_star_delta',
        observed_value: meta.dq_status === 'warn' ? 74 : meta.dq_status === 'degraded' ? 48 : 96,
        reference_value: 100,
        completeness_ratio: meta.dq_status === 'warn' ? 0.74 : meta.dq_status === 'degraded' ? 0.48 : 0.96,
        status: meta.dq_status,
        notes:
          meta.dq_status === 'warn'
            ? 'Partial undercount detected (74% of GitHub API delta). Raw GH Archive count preserved.'
            : meta.dq_status === 'degraded'
              ? 'Severe undercount detected (48% of GitHub API delta). Raw value shown without silent backfill.'
              : 'Within expected completeness threshold (>= 85%).',
      },
    ],
  };
}

export function buildPreviewCompare(a: string, b: string, range: RangeKey): ComparePayload {
  return {
    range,
    left: buildSeries(a, range),
    right: buildSeries(b, range),
  };
}

export function buildPreviewStatus(): PipelineStatusPayload {
  const now = new Date();
  const ago = (mins: number) => new Date(now.getTime() - mins * 60_000).toISOString();
  return {
    generated_at: now.toISOString(),
    jobs: [
      { job_name: 'bluesky_matcher', cursor_time: ago(9), last_run_ended_at: ago(9), last_status: 'ok', rows_processed: 412, last_error: null, lag_seconds: 540 },
      { job_name: 'hn_fetcher', cursor_time: ago(14), last_run_ended_at: ago(14), last_status: 'ok', rows_processed: 86, last_error: null, lag_seconds: 840 },
      { job_name: 'gh_archive_sync', cursor_time: ago(380), last_run_ended_at: ago(380), last_status: 'ok', rows_processed: 36, last_error: null, lag_seconds: 22800 },
      { job_name: 'package_sync', cursor_time: ago(375), last_run_ended_at: ago(375), last_status: 'ok', rows_processed: 59, last_error: null, lag_seconds: 22500 },
      { job_name: 'dq_audit', cursor_time: ago(370), last_run_ended_at: ago(370), last_status: 'ok', rows_processed: 36, last_error: null, lag_seconds: 22200 },
      { job_name: 'trust_sync', cursor_time: ago(4200), last_run_ended_at: ago(4200), last_status: 'ok', rows_processed: 68, last_error: null, lag_seconds: 252000 },
      { job_name: 'social_ttl_prune', cursor_time: ago(365), last_run_ended_at: ago(365), last_status: 'ok', rows_processed: 1240, last_error: null, lag_seconds: 21900 },
    ],
    data_quality_7d: { ok: 214, warn: 26, degraded: 5, inconclusive: 7 },
  };
}
