import type {
  ComparePayload,
  DqCheck,
  PipelineStatusPayload,
  ProjectPoint,
  ProjectTimeseriesPayload,
  QuadrantKey,
  RangeKey,
} from './types';

/**
 * Deterministic 36-project preview snapshot matching seed/projects.yaml, used ONLY
 * when no live StackPulse FastAPI backend is reachable (e.g., offline static preview).
 * The UI always labels Preview Mode explicitly.
 */
export const PROJECT_GITHUB_REPO: Record<string, string> = {
  // OLAP & Analytical Engines (6)
  duckdb: 'duckdb/duckdb',
  clickhouse: 'ClickHouse/ClickHouse',
  trino: 'trinodb/trino',
  'apache-doris': 'apache/doris',
  'apache-datafusion': 'apache/datafusion',
  polars: 'pola-rs/polars',
  // Open Table Formats & Lakehouse (5)
  'apache-iceberg': 'apache/iceberg',
  'delta-lake': 'delta-io/delta',
  'apache-hudi': 'apache/hudi',
  'apache-arrow': 'apache/arrow',
  'apache-paimon': 'apache/paimon',
  // Streaming & Messaging (5)
  'apache-kafka': 'apache/kafka',
  redpanda: 'redpanda-data/redpanda',
  'apache-flink': 'apache/flink',
  risingwave: 'risingwavelabs/risingwave',
  nats: 'nats-io/nats-server',
  // Operational Databases & Extensions (6)
  postgresql: 'postgres/postgres',
  'cloudnative-pg': 'cloudnative-pg/cloudnative-pg',
  supabase: 'supabase/supabase',
  neon: 'neondatabase/neon',
  pgvector: 'pgvector/pgvector',
  sqlite: 'sqlite/sqlite',
  // Orchestration, Transformation & Ingestion (7)
  'dbt-core': 'dbt-labs/dbt-core',
  sqlmesh: 'TobikoData/sqlmesh',
  'apache-airflow': 'apache/airflow',
  dagster: 'dagster-io/dagster',
  kestra: 'kestra-io/kestra',
  dlt: 'dlt-hub/dlt',
  sqlglot: 'tobymao/sqlglot',
  // AI Data Infrastructure & Vector DBs (4)
  lancedb: 'lancedb/lancedb',
  qdrant: 'qdrant/qdrant',
  chroma: 'chroma-core/chroma',
  vllm: 'vllm-project/vllm',
  // Observability & Platform (3)
  'opentelemetry-collector': 'open-telemetry/opentelemetry-collector',
  prometheus: 'prometheus/prometheus',
  openobserve: 'openobserve/openobserve',
};

const PROJECT_REGISTRIES: Record<string, Array<{ registry: string; pkg: string; scale: number }>> = {
  duckdb: [
    { registry: 'pypi', pkg: 'duckdb', scale: 1.0 },
    { registry: 'npm', pkg: '@duckdb/duckdb-wasm', scale: 0.24 },
  ],
  clickhouse: [
    { registry: 'dockerhub', pkg: 'clickhouse/clickhouse-server', scale: 1.15 },
    { registry: 'pypi', pkg: 'clickhouse-connect', scale: 0.42 },
  ],
  trino: [
    { registry: 'dockerhub', pkg: 'trinodb/trino', scale: 0.9 },
    { registry: 'pypi', pkg: 'trino', scale: 0.35 },
  ],
  'apache-doris': [{ registry: 'dockerhub', pkg: 'apache/doris', scale: 0.52 }],
  'apache-datafusion': [{ registry: 'crates', pkg: 'datafusion', scale: 0.6 }],
  polars: [
    { registry: 'pypi', pkg: 'polars', scale: 1.1 },
    { registry: 'crates', pkg: 'polars', scale: 0.18 },
  ],
  'apache-iceberg': [
    { registry: 'pypi', pkg: 'pyiceberg', scale: 0.72 },
    { registry: 'dockerhub', pkg: 'apache/iceberg-rest-fixture', scale: 0.22 },
  ],
  'delta-lake': [
    { registry: 'pypi', pkg: 'deltalake', scale: 0.68 },
    { registry: 'crates', pkg: 'deltalake', scale: 0.16 },
  ],
  'apache-arrow': [
    { registry: 'pypi', pkg: 'pyarrow', scale: 1.45 },
    { registry: 'npm', pkg: 'apache-arrow', scale: 0.32 },
  ],
  'apache-kafka': [
    { registry: 'dockerhub', pkg: 'apache/kafka', scale: 1.1 },
    { registry: 'pypi', pkg: 'confluent-kafka', scale: 0.48 },
  ],
  redpanda: [{ registry: 'dockerhub', pkg: 'redpandadata/redpanda', scale: 0.64 }],
  'apache-flink': [
    { registry: 'dockerhub', pkg: 'library/flink', scale: 0.85 },
    { registry: 'pypi', pkg: 'apache-flink', scale: 0.2 },
  ],
  risingwave: [{ registry: 'dockerhub', pkg: 'risingwavelabs/risingwave', scale: 0.44 }],
  nats: [
    { registry: 'dockerhub', pkg: 'library/nats', scale: 0.78 },
    { registry: 'npm', pkg: 'nats', scale: 0.3 },
  ],
  postgresql: [
    { registry: 'dockerhub', pkg: 'library/postgres', scale: 1.55 },
    { registry: 'pypi', pkg: 'psycopg', scale: 0.62 },
  ],
  supabase: [
    { registry: 'npm', pkg: '@supabase/supabase-js', scale: 0.95 },
    { registry: 'pypi', pkg: 'supabase', scale: 0.28 },
  ],
  neon: [
    { registry: 'npm', pkg: '@neondatabase/serverless', scale: 0.62 },
    { registry: 'dockerhub', pkg: 'neondatabase/neon', scale: 0.25 },
  ],
  pgvector: [
    { registry: 'dockerhub', pkg: 'pgvector/pgvector', scale: 0.84 },
    { registry: 'pypi', pkg: 'pgvector', scale: 0.36 },
  ],
  sqlite: [{ registry: 'npm', pkg: 'better-sqlite3', scale: 0.88 }],
  'dbt-core': [{ registry: 'pypi', pkg: 'dbt-core', scale: 0.98 }],
  sqlmesh: [{ registry: 'pypi', pkg: 'sqlmesh', scale: 0.42 }],
  'apache-airflow': [
    { registry: 'pypi', pkg: 'apache-airflow', scale: 1.05 },
    { registry: 'dockerhub', pkg: 'apache/airflow', scale: 0.55 },
  ],
  dagster: [
    { registry: 'pypi', pkg: 'dagster', scale: 0.74 },
    { registry: 'dockerhub', pkg: 'dagster/dagster-celery-k8s', scale: 0.26 },
  ],
  kestra: [{ registry: 'dockerhub', pkg: 'kestra/kestra', scale: 0.48 }],
  dlt: [{ registry: 'pypi', pkg: 'dlt', scale: 0.58 }],
  sqlglot: [{ registry: 'pypi', pkg: 'sqlglot', scale: 0.86 }],
  lancedb: [
    { registry: 'pypi', pkg: 'lancedb', scale: 0.46 },
    { registry: 'npm', pkg: '@lancedb/lancedb', scale: 0.16 },
  ],
  qdrant: [
    { registry: 'dockerhub', pkg: 'qdrant/qdrant', scale: 0.72 },
    { registry: 'pypi', pkg: 'qdrant-client', scale: 0.48 },
  ],
  chroma: [
    { registry: 'pypi', pkg: 'chromadb', scale: 0.82 },
    { registry: 'dockerhub', pkg: 'chromadb/chroma', scale: 0.34 },
  ],
  vllm: [
    { registry: 'pypi', pkg: 'vllm', scale: 0.92 },
    { registry: 'dockerhub', pkg: 'vllm/vllm-openai', scale: 0.65 },
  ],
  'opentelemetry-collector': [{ registry: 'dockerhub', pkg: 'otel/opentelemetry-collector', scale: 1.25 }],
  prometheus: [{ registry: 'dockerhub', pkg: 'prom/prometheus', scale: 1.38 }],
  openobserve: [{ registry: 'dockerhub', pkg: 'openobserve/openobserve', scale: 0.42 }],
};

export const PREVIEW_PROJECTS: ProjectPoint[] = [
  // OLAP & Analytical Engines (6)
  { project_id: 'duckdb', display_name: 'DuckDB', category: 'olap', hype_score: 94.2, adoption_score: 91.5, quadrant: 'breakout', scorecard_score: 8.6, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'clickhouse', display_name: 'ClickHouse', category: 'olap', hype_score: 76.4, adoption_score: 88.2, quadrant: 'breakout', scorecard_score: 8.9, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'trino', display_name: 'Trino', category: 'olap', hype_score: 38.4, adoption_score: 74.0, quadrant: 'quiet_workhorse', scorecard_score: 8.4, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'apache-doris', display_name: 'Apache Doris', category: 'olap', hype_score: 32.8, adoption_score: 54.6, quadrant: 'quiet_workhorse', scorecard_score: 7.7, open_advisories: 1, dq_status: 'ok' },
  { project_id: 'apache-datafusion', display_name: 'Apache DataFusion', category: 'olap', hype_score: 71.0, adoption_score: 75.8, quadrant: 'breakout', scorecard_score: 8.3, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'polars', display_name: 'Polars', category: 'olap', hype_score: 81.5, adoption_score: 86.0, quadrant: 'breakout', scorecard_score: 8.1, open_advisories: 0, dq_status: 'ok' },

  // Open Table Formats & Lakehouse (5)
  { project_id: 'apache-iceberg', display_name: 'Apache Iceberg', category: 'lakehouse', hype_score: 89.1, adoption_score: 84.7, quadrant: 'breakout', scorecard_score: 8.4, open_advisories: 0, dq_status: 'warn' },
  { project_id: 'delta-lake', display_name: 'Delta Lake', category: 'lakehouse', hype_score: 62.0, adoption_score: 79.3, quadrant: 'breakout', scorecard_score: 7.9, open_advisories: 1, dq_status: 'ok' },
  { project_id: 'apache-hudi', display_name: 'Apache Hudi', category: 'lakehouse', hype_score: 28.4, adoption_score: null, quadrant: 'insufficient_data', scorecard_score: 7.5, open_advisories: 0, dq_status: 'inconclusive' },
  { project_id: 'apache-arrow', display_name: 'Apache Arrow', category: 'lakehouse', hype_score: 36.8, adoption_score: 94.8, quadrant: 'quiet_workhorse', scorecard_score: 8.9, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'apache-paimon', display_name: 'Apache Paimon', category: 'lakehouse', hype_score: null, adoption_score: 38.5, quadrant: 'insufficient_data', scorecard_score: 7.8, open_advisories: 0, dq_status: 'inconclusive' },

  // Streaming & Messaging (5)
  { project_id: 'apache-kafka', display_name: 'Apache Kafka', category: 'streaming', hype_score: 41.5, adoption_score: 90.1, quadrant: 'quiet_workhorse', scorecard_score: 8.8, open_advisories: 1, dq_status: 'ok' },
  { project_id: 'redpanda', display_name: 'Redpanda', category: 'streaming', hype_score: 58.6, adoption_score: 64.2, quadrant: 'breakout', scorecard_score: 7.6, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'apache-flink', display_name: 'Apache Flink', category: 'streaming', hype_score: 34.2, adoption_score: 76.5, quadrant: 'quiet_workhorse', scorecard_score: 8.2, open_advisories: 1, dq_status: 'ok' },
  { project_id: 'risingwave', display_name: 'RisingWave', category: 'streaming', hype_score: 52.1, adoption_score: 41.2, quadrant: 'hype_heavy', scorecard_score: 7.3, open_advisories: 0, dq_status: 'inconclusive' },
  { project_id: 'nats', display_name: 'NATS', category: 'streaming', hype_score: 44.8, adoption_score: 71.4, quadrant: 'quiet_workhorse', scorecard_score: 8.6, open_advisories: 0, dq_status: 'ok' },

  // Operational Databases & Extensions (6)
  { project_id: 'postgresql', display_name: 'PostgreSQL', category: 'db', hype_score: 46.2, adoption_score: 96.4, quadrant: 'quiet_workhorse', scorecard_score: 9.2, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'cloudnative-pg', display_name: 'CloudNativePG', category: 'db', hype_score: 54.8, adoption_score: 78.9, quadrant: 'breakout', scorecard_score: 8.7, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'supabase', display_name: 'Supabase', category: 'db', hype_score: 84.6, adoption_score: 82.8, quadrant: 'breakout', scorecard_score: 7.9, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'neon', display_name: 'Neon', category: 'db', hype_score: 72.4, adoption_score: 61.5, quadrant: 'breakout', scorecard_score: 7.8, open_advisories: 0, dq_status: 'warn' },
  { project_id: 'pgvector', display_name: 'pgvector', category: 'db', hype_score: 68.3, adoption_score: 82.4, quadrant: 'breakout', scorecard_score: 7.8, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'sqlite', display_name: 'SQLite', category: 'db', hype_score: 26.5, adoption_score: 92.2, quadrant: 'quiet_workhorse', scorecard_score: 8.5, open_advisories: 0, dq_status: 'ok' },

  // Orchestration, Transformation & Ingestion (7)
  { project_id: 'dbt-core', display_name: 'dbt Core', category: 'orchestration', hype_score: 48.0, adoption_score: 85.4, quadrant: 'quiet_workhorse', scorecard_score: 8.2, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'sqlmesh', display_name: 'SQLMesh', category: 'orchestration', hype_score: 74.2, adoption_score: 57.6, quadrant: 'breakout', scorecard_score: 7.4, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'apache-airflow', display_name: 'Apache Airflow', category: 'orchestration', hype_score: 30.8, adoption_score: 87.2, quadrant: 'quiet_workhorse', scorecard_score: 8.5, open_advisories: 1, dq_status: 'ok' },
  { project_id: 'dagster', display_name: 'Dagster', category: 'orchestration', hype_score: 56.4, adoption_score: 70.2, quadrant: 'breakout', scorecard_score: 7.8, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'kestra', display_name: 'Kestra', category: 'orchestration', hype_score: 61.3, adoption_score: 47.9, quadrant: 'hype_heavy', scorecard_score: 7.6, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'dlt', display_name: 'dlt (data load tool)', category: 'orchestration', hype_score: 66.8, adoption_score: 69.5, quadrant: 'breakout', scorecard_score: 7.5, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'sqlglot', display_name: 'SQLGlot', category: 'orchestration', hype_score: 42.6, adoption_score: 77.2, quadrant: 'quiet_workhorse', scorecard_score: 7.9, open_advisories: 0, dq_status: 'ok' },

  // AI Data Infrastructure & Vector DBs (4)
  { project_id: 'lancedb', display_name: 'LanceDB', category: 'ai-infra', hype_score: 79.0, adoption_score: 44.3, quadrant: 'hype_heavy', scorecard_score: 7.1, open_advisories: 0, dq_status: 'warn' },
  { project_id: 'qdrant', display_name: 'Qdrant', category: 'ai-infra', hype_score: 64.5, adoption_score: 73.1, quadrant: 'breakout', scorecard_score: 8.0, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'chroma', display_name: 'Chroma', category: 'ai-infra', hype_score: 59.2, adoption_score: 67.8, quadrant: 'breakout', scorecard_score: 7.2, open_advisories: 1, dq_status: 'ok' },
  { project_id: 'vllm', display_name: 'vLLM', category: 'ai-infra', hype_score: 91.4, adoption_score: 89.2, quadrant: 'breakout', scorecard_score: 7.7, open_advisories: 2, dq_status: 'ok' },

  // Observability & Platform (3)
  { project_id: 'opentelemetry-collector', display_name: 'OpenTelemetry Collector', category: 'observability', hype_score: 44.0, adoption_score: 93.0, quadrant: 'quiet_workhorse', scorecard_score: 9.0, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'prometheus', display_name: 'Prometheus', category: 'observability', hype_score: 29.4, adoption_score: 95.2, quadrant: 'quiet_workhorse', scorecard_score: 9.1, open_advisories: 0, dq_status: 'ok' },
  { project_id: 'openobserve', display_name: 'OpenObserve', category: 'observability', hype_score: 69.5, adoption_score: 42.0, quadrant: 'hype_heavy', scorecard_score: 6.9, open_advisories: 0, dq_status: 'degraded' },
];

function hashProject(projectId: string): number {
  let h = 0;
  for (let i = 0; i < projectId.length; i += 1) {
    h = (h * 31 + projectId.charCodeAt(i)) % 10000;
  }
  return h;
}

function classifyQuadrant(hype: number | null, adoption: number | null): QuadrantKey {
  if (hype === null || adoption === null) return 'insufficient_data';
  if (hype >= 50 && adoption >= 50) return 'breakout';
  if (hype >= 50 && adoption < 50) return 'hype_heavy';
  if (hype < 50 && adoption >= 50) return 'quiet_workhorse';
  return 'emerging';
}

function clampScore(value: number): number {
  return Math.round(Math.min(98, Math.max(4, value)) * 10) / 10;
}

export function getPreviewProjects(range: RangeKey, category?: string): ProjectPoint[] {
  const base =
    category && category !== 'all'
      ? PREVIEW_PROJECTS.filter((p) => p.category === category)
      : PREVIEW_PROJECTS;

  if (range === '30d') {
    return base.map((p) => ({ ...p }));
  }

  return base.map((p) => {
    const seed = hashProject(p.project_id);
    const dir = seed % 2 === 0 ? 1 : -1;
    const hypeDelta = range === '7d' ? ((seed % 11) + 2) * dir : ((seed % 9) + 1) * -dir;
    const adoptDelta = range === '7d' ? ((seed % 7) - 3) * 1.1 : ((seed % 8) + 1) * (seed % 3 === 0 ? 1 : -0.7);

    const hype_score = p.hype_score === null ? null : clampScore(p.hype_score + hypeDelta);
    const adoption_score = p.adoption_score === null ? null : clampScore(p.adoption_score + adoptDelta);

    return {
      ...p,
      hype_score,
      adoption_score,
      quadrant: classifyQuadrant(hype_score, adoption_score),
    };
  });
}

export function buildPreviewTimeseries(projectId: string, range: RangeKey): ProjectTimeseriesPayload {
  const meta = PREVIEW_PROJECTS.find((p) => p.project_id === projectId) ?? PREVIEW_PROJECTS[0];
  const days = range === '7d' ? 7 : range === '90d' ? 90 : 30;
  const seed = hashProject(meta.project_id);
  const baseStars = 18 + (seed % 78);
  const baseDl = 36_000 + (seed % 160) * 1400;
  const baseBsky = 6 + (seed % 18);
  const baseHn = 2 + (seed % 9);

  const registries = PROJECT_REGISTRIES[meta.project_id] ?? [];
  const today = new Date();

  const github = [];
  const packages = [];
  const social = [];

  for (let i = days - 1; i >= 0; i -= 1) {
    const d = new Date(today);
    d.setUTCDate(today.getUTCDate() - i);
    const iso = d.toISOString().slice(0, 10);
    const idx = days - i;
    const wave = Math.sin((idx + seed) * 0.48);
    const seasonal = Math.cos((idx + seed) * 0.21);
    const trend = (idx / days) * 18;

    github.push({
      date_day: iso,
      star_count: Math.max(3, Math.round(baseStars + trend + wave * 11 + seasonal * 5)),
      fork_count: Math.max(1, Math.round(baseStars * 0.2 + wave * 3)),
      code_event_count: Math.max(12, Math.round(baseStars * 1.9 + wave * 24 + trend * 1.5)),
      issue_count: Math.max(2, Math.round(baseStars * 0.42 + wave * 6)),
      release_count: i % 8 === 0 ? 1 : 0,
      unique_contributors: Math.max(4, Math.round(14 + (seed % 34) + wave * 5 + seasonal * 3)),
    });

    if (meta.adoption_score !== null && registries.length > 0) {
      for (const reg of registries) {
        const regWave = Math.sin((idx + seed + reg.pkg.length) * 0.45);
        packages.push({
          date_day: iso,
          registry: reg.registry,
          package_name: reg.pkg,
          downloads_daily: Math.max(
            800,
            Math.round((baseDl + trend * 950 + regWave * 11_000) * reg.scale)
          ),
          downloads_total: null,
        });
      }
    }

    if (meta.hype_score !== null) {
      social.push({
        date_day: iso,
        source: 'bluesky',
        mentions: Math.max(1, Math.round(baseBsky + trend * 0.35 + wave * 5)),
      });
      social.push({
        date_day: iso,
        source: 'hackernews',
        mentions: Math.max(0, Math.round(baseHn + trend * 0.2 + seasonal * 3)),
      });
    }
  }

  // 7 days of DQ checks ordered window_date DESC (matching API SQL order)
  const data_quality: DqCheck[] = [];
  for (let i = 0; i < 7; i += 1) {
    const d = new Date(today);
    d.setUTCDate(today.getUTCDate() - i);
    const iso = d.toISOString().slice(0, 10);

    const status =
      i === 0
        ? meta.dq_status
        : meta.dq_status === 'degraded' && i <= 1
          ? 'degraded'
          : meta.dq_status === 'warn' && i === 1
            ? 'warn'
            : meta.dq_status === 'inconclusive' && i <= 2
              ? 'inconclusive'
              : 'ok';

    const refVal = 90 + ((seed + i * 7) % 35);
    let obsVal: number | null = null;
    let ratio: number | null = null;
    let notes = '';

    if (status === 'ok') {
      ratio = Math.round((0.92 + ((seed + i) % 8) * 0.01) * 1000) / 1000;
      obsVal = Math.round(refVal * ratio);
      notes = `Within expected completeness threshold (>= 85%). Raw GH Archive count preserved (${Math.round(ratio * 100)}%).`;
    } else if (status === 'warn') {
      ratio = 0.74;
      obsVal = Math.round(refVal * ratio);
      notes = 'Partial undercount detected (74% of GitHub REST API delta). Raw GH Archive count preserved · no backfill.';
    } else if (status === 'degraded') {
      ratio = 0.48;
      obsVal = Math.round(refVal * ratio);
      notes = 'Severe undercount detected (48% of GitHub REST API delta). Raw value shown without silent backfill.';
    } else {
      obsVal = 0;
      ratio = null;
      notes = 'Reference delta too small or snapshot pending; audit abstained honestly (inconclusive).';
    }

    data_quality.push({
      window_date: iso,
      source: 'gh_archive',
      metric_name: 'daily_star_delta',
      observed_value: obsVal,
      reference_value: status === 'inconclusive' ? 0 : refVal,
      completeness_ratio: ratio,
      status,
      notes,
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
    data_quality,
  };
}

export function buildPreviewCompare(a: string, b: string, range: RangeKey): ComparePayload {
  return {
    range,
    left: buildPreviewTimeseries(a, range),
    right: buildPreviewTimeseries(b, range),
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
      { job_name: 'package_sync', cursor_time: ago(375), last_run_ended_at: ago(375), last_status: 'ok', rows_processed: 63, last_error: null, lag_seconds: 22500 },
      { job_name: 'dq_audit', cursor_time: ago(370), last_run_ended_at: ago(370), last_status: 'ok', rows_processed: 36, last_error: null, lag_seconds: 22200 },
      { job_name: 'trust_sync', cursor_time: ago(4200), last_run_ended_at: ago(4200), last_status: 'ok', rows_processed: 72, last_error: null, lag_seconds: 252000 },
      { job_name: 'social_ttl_prune', cursor_time: ago(365), last_run_ended_at: ago(365), last_status: 'ok', rows_processed: 1240, last_error: null, lag_seconds: 21900 },
    ],
    data_quality_7d: { ok: 214, warn: 26, degraded: 5, inconclusive: 7 },
  };
}
