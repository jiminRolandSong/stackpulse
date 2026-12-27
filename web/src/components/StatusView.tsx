import type { PipelineStatusPayload } from '../types';

interface StatusViewProps {
  status: PipelineStatusPayload | null;
}

function formatLag(seconds: number | null): string {
  if (seconds === null || seconds === undefined) return '—';
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  if (seconds < 86400) return `${(seconds / 3600).toFixed(1)}h`;
  return `${(seconds / 86400).toFixed(1)}d`;
}

export function StatusView({ status }: StatusViewProps) {
  const dq = status?.data_quality_7d ?? {};
  const totalChecks = Object.values(dq).reduce((a, b) => a + b, 0);
  const okChecks = dq.ok ?? 0;
  const okRate = totalChecks > 0 ? `${Math.round((okChecks / totalChecks) * 100)}%` : '—';
  const failedJobs = (status?.jobs ?? []).filter((j) => j.last_status === 'failed').length;

  return (
    <section aria-label="Live pipeline health and SLO status">
      <div className="page-header">
        <div>
          <h1>Live Pipeline Health &amp; Data Quality SLO</h1>
          <p className="page-subtitle">
            Every StackPulse chart is backed by public watermarks and daily GH Archive vs. GitHub REST API completeness audits. Missing upstream events are flagged transparently rather than silently fabricated.
          </p>
        </div>
        <span className={`badge ${failedJobs === 0 ? 'badge-ok' : 'badge-degraded'}`}>
          {failedJobs === 0 ? 'All Ingestion Pipelines Operational' : `${failedJobs} Job Failure(s)`}
        </span>
      </div>

      <div className="kpi-strip">
        <div className="panel">
          <div className="metric-label">Tracked Jobs</div>
          <div className="metric-val">{status?.jobs.length ?? 0}</div>
        </div>
        <div className="panel">
          <div className="metric-label">7d DQ Completeness (OK)</div>
          <div className="metric-val">{okRate}</div>
        </div>
        <div className="panel">
          <div className="metric-label">7d Warn / Degraded</div>
          <div className="metric-val">{(dq.warn ?? 0) + (dq.degraded ?? 0)}</div>
        </div>
        <div className="panel">
          <div className="metric-label">Monthly Budget Envelope</div>
          <div className="metric-val">$0.50–$5.50</div>
        </div>
      </div>

      <div className="panel table-panel">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
          <h2 style={{ fontSize: 17 }}>Ingestion Watermarks</h2>
          <span className="mono" style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
            Snapshot: {status?.generated_at ? status.generated_at.slice(0, 19).replace('T', ' ') + ' UTC' : '—'}
          </span>
        </div>

        <table className="data-table">
          <thead>
            <tr>
              <th>Job</th>
              <th>Status</th>
              <th>Lag</th>
              <th>Rows Processed</th>
              <th>Last Error</th>
            </tr>
          </thead>
          <tbody>
            {(status?.jobs ?? []).map((job) => {
              const badgeClass =
                job.last_status === 'ok'
                  ? 'badge-ok'
                  : job.last_status === 'failed'
                    ? 'badge-degraded'
                    : 'badge-inconclusive';
              return (
                <tr key={job.job_name}>
                  <td className="mono" style={{ fontWeight: 600 }}>{job.job_name}</td>
                  <td>
                    <span className={`badge ${badgeClass}`}>{job.last_status ?? 'unknown'}</span>
                  </td>
                  <td className="mono">{formatLag(job.lag_seconds)}</td>
                  <td className="mono">{job.rows_processed.toLocaleString()}</td>
                  <td style={{ color: 'var(--ink-secondary)' }}>{job.last_error ?? 'None'}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
