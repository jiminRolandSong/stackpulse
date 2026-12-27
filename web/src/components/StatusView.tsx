import type { PipelineStatusPayload } from '../types';
import { formatUtcStamp } from '../utils/series';

interface StatusViewProps {
  status: PipelineStatusPayload | null;
  isLive: boolean;
  loading: boolean;
  onRefresh: () => void;
}

const JOB_SLO: Record<string, { cadence: string; maxLagSeconds: number; thresholdLabel: string }> = {
  bluesky_matcher: { cadence: 'Every 30m', maxLagSeconds: 2 * 3600, thresholdLabel: '< 2h' },
  hn_fetcher: { cadence: 'Every 30m', maxLagSeconds: 2 * 3600, thresholdLabel: '< 2h' },
  gh_archive_sync: { cadence: 'Daily', maxLagSeconds: 36 * 3600, thresholdLabel: '< 36h' },
  github_api_sync: { cadence: 'Daily', maxLagSeconds: 36 * 3600, thresholdLabel: '< 36h' },
  github_api_audit: { cadence: 'Daily', maxLagSeconds: 36 * 3600, thresholdLabel: '< 36h' },
  package_sync: { cadence: 'Daily', maxLagSeconds: 36 * 3600, thresholdLabel: '< 36h' },
  dq_audit: { cadence: 'Daily', maxLagSeconds: 36 * 3600, thresholdLabel: '< 36h' },
  social_ttl_prune: { cadence: 'Daily', maxLagSeconds: 36 * 3600, thresholdLabel: '< 36h' },
  trust_sync: { cadence: 'Weekly', maxLagSeconds: 8 * 86400, thresholdLabel: '< 8d' },
};

function formatLag(seconds: number | null): string {
  if (seconds === null || seconds === undefined) return '—';
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  if (seconds < 86400) return `${(seconds / 3600).toFixed(1)}h`;
  return `${(seconds / 86400).toFixed(1)}d`;
}

export function StatusView({ status, isLive, loading, onRefresh }: StatusViewProps) {
  const dq = status?.data_quality_7d ?? {};
  const okCount = dq.ok ?? 0;
  const warnCount = dq.warn ?? 0;
  const degradedCount = dq.degraded ?? 0;
  const inconclusiveCount = dq.inconclusive ?? 0;
  const totalChecks = okCount + warnCount + degradedCount + inconclusiveCount;
  const okRate = totalChecks > 0 ? `${Math.round((okCount / totalChecks) * 100)}%` : '—';

  const jobs = status?.jobs ?? [];
  const failedJobs = jobs.filter((j) => j.last_status === 'failed').length;
  const breachedJobs = jobs.filter((j) => {
    const slo = JOB_SLO[j.job_name];
    return slo && j.lag_seconds !== null && j.lag_seconds > slo.maxLagSeconds;
  }).length;

  const pct = (count: number) => (totalChecks > 0 ? (count / totalChecks) * 100 : 0);

  return (
    <section aria-label="Live pipeline health and SLO status">
      <div className="page-header">
        <div>
          <h1>Pipeline Health &amp; SLO</h1>
          <p className="page-subtitle">
            Public watermarks and daily checks of how many of the last 30 days have GitHub data for each project.
          </p>
        </div>
        <div className="header-actions">
          <span className={`badge ${failedJobs === 0 && breachedJobs === 0 ? 'badge-ok' : 'badge-degraded'}`}>
            {failedJobs > 0
              ? `${failedJobs} Job Failure(s)`
              : breachedJobs > 0
                ? `${breachedJobs} SLO Breach(es)`
                : 'All Pipelines Within SLO'}
          </span>
          <button
            id="status-refresh-btn"
            type="button"
            className="secondary-action"
            onClick={onRefresh}
            disabled={loading}
          >
            {loading ? 'Refreshing…' : 'Refresh'}
          </button>
        </div>
      </div>

      <div className="status-summary-bar" role="group" aria-label="Pipeline summary">
        <div className="status-summary-cell">
          <div className="metric-label">Tracked Jobs</div>
          <div className="metric-val">{jobs.length}</div>
        </div>
        <div className="status-summary-cell">
          <div className="metric-label">7d DQ OK Rate</div>
          <div className="metric-val">{okRate}</div>
        </div>
        <div className="status-summary-cell">
          <div className="metric-label">7d Warn / Degraded</div>
          <div className="metric-val">{warnCount + degradedCount}</div>
        </div>
        <div className="status-summary-cell">
          <div className="metric-label">Budget Envelope</div>
          <div className="metric-val">$0.50–$5.50</div>
        </div>
      </div>

      {/* 7-day DQ Distribution Stacked Bar */}
      <div className="panel dq-dist-panel">
        <div className="panel-header" style={{ marginBottom: 4 }}>
          <h2 className="panel-title">7-Day Data Quality Distribution</h2>
          <span className="mono panel-meta">{totalChecks} total checks</span>
        </div>

        <div
          className="dq-stacked-bar"
          role="img"
          aria-label={`7-day data quality checks: ${okCount} ok, ${warnCount} warn, ${degradedCount} degraded, ${inconclusiveCount} inconclusive`}
        >
          {okCount > 0 && <div className="dq-seg-ok" style={{ width: `${pct(okCount)}%` }} title={`OK: ${okCount}`} />}
          {warnCount > 0 && <div className="dq-seg-warn" style={{ width: `${pct(warnCount)}%` }} title={`Warn: ${warnCount}`} />}
          {degradedCount > 0 && (
            <div className="dq-seg-degraded" style={{ width: `${pct(degradedCount)}%` }} title={`Degraded: ${degradedCount}`} />
          )}
          {inconclusiveCount > 0 && (
            <div
              className="dq-seg-inconclusive"
              style={{ width: `${pct(inconclusiveCount)}%` }}
              title={`Inconclusive: ${inconclusiveCount}`}
            />
          )}
        </div>

        <div className="dq-legend-grid">
          <span className="dq-legend-item">
            <span className="dq-legend-swatch dq-seg-ok" />
            <span>OK</span>
            <strong className="mono">{okCount} ({Math.round(pct(okCount))}%)</strong>
          </span>
          <span className="dq-legend-item">
            <span className="dq-legend-swatch dq-seg-warn" />
            <span>Warn</span>
            <strong className="mono">{warnCount} ({Math.round(pct(warnCount))}%)</strong>
          </span>
          <span className="dq-legend-item">
            <span className="dq-legend-swatch dq-seg-degraded" />
            <span>Degraded</span>
            <strong className="mono">{degradedCount} ({Math.round(pct(degradedCount))}%)</strong>
          </span>
          <span className="dq-legend-item">
            <span className="dq-legend-swatch dq-seg-inconclusive" />
            <span>Inconclusive</span>
            <strong className="mono">{inconclusiveCount} ({Math.round(pct(inconclusiveCount))}%)</strong>
          </span>
        </div>

        <p className="dq-policy-note">
          <strong>Why not GH Archive:</strong> Its public files have been missing most events since October 2026, so stars, commits, and contributors come from the GitHub API. GH Archive rows are still collected and kept unchanged, but they are not shown or scored.
          {!isLive ? ' (Preview telemetry snapshot active.)' : ''}
        </p>
      </div>

      {/* Ingestion Watermarks Table */}
      <div className="panel table-panel">
        <div className="panel-header">
          <h2 className="panel-title">Ingestion Watermarks &amp; SLO Health</h2>
          <span className="mono panel-meta">
            Snapshot: {formatUtcStamp(status?.generated_at ?? null)}
          </span>
        </div>

        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th>Job</th>
                <th>Cadence &amp; SLO</th>
                <th>Status</th>
                <th>Lag</th>
                <th>SLO Health</th>
                <th>Last Run (UTC)</th>
                <th>Rows</th>
                <th>Last Error</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => {
                const badgeClass =
                  job.last_status === 'ok'
                    ? 'badge-ok'
                    : job.last_status === 'failed'
                      ? 'badge-degraded'
                      : 'badge-inconclusive';
                const slo = JOB_SLO[job.job_name];
                const isBreached =
                  slo !== undefined && job.lag_seconds !== null && job.lag_seconds > slo.maxLagSeconds;
                const sloKnown = slo !== undefined && job.lag_seconds !== null;

                return (
                  <tr key={job.job_name}>
                    <td className="mono" style={{ fontWeight: 600 }}>{job.job_name}</td>
                    <td className="mono" style={{ color: 'var(--ink-secondary)' }}>
                      {slo ? `${slo.cadence} · ${slo.thresholdLabel}` : 'Custom'}
                    </td>
                    <td>
                      <span className={`badge ${badgeClass}`}>{job.last_status ?? 'unknown'}</span>
                    </td>
                    <td className="mono">{formatLag(job.lag_seconds)}</td>
                    <td>
                      {sloKnown ? (
                        <span className={`badge ${isBreached ? 'badge-degraded' : 'badge-ok'}`}>
                          {isBreached ? 'SLO Breach' : 'Within SLO'}
                        </span>
                      ) : (
                        <span className="badge badge-inconclusive">Unknown</span>
                      )}
                    </td>
                    <td className="mono" style={{ fontSize: 11.5, color: 'var(--ink-secondary)' }}>
                      {formatUtcStamp(job.last_run_ended_at)}
                    </td>
                    <td className="mono">{job.rows_processed.toLocaleString()}</td>
                    <td className="status-error-cell" title={job.last_error ?? undefined}>
                      {job.last_error ?? 'None'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
