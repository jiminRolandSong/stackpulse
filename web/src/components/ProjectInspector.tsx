import { useMemo, useState } from 'react';
import { PROJECT_GITHUB_REPO } from '../sampleData';
import type { ProjectPoint, ProjectTimeseriesPayload, QuadrantKey, RangeKey } from '../types';
import {
  aggregateGithubByDate,
  aggregatePackagesByDate,
  aggregateSocialByDate,
  formatCompactNumber,
  seriesToOrderedArray,
  toSafeNumber,
} from '../utils/series';

interface ProjectInspectorProps {
  project: ProjectPoint;
  allProjects: ProjectPoint[];
  range: RangeKey;
  timeseries: ProjectTimeseriesPayload | null;
  onCompare: (leftId: string, rightId: string) => void;
}

const QUADRANT_LABELS: Record<QuadrantKey, string> = {
  breakout: 'Breakout · High Hype & Adoption',
  hype_heavy: 'Hype-Heavy · Buzz Ahead of Adoption',
  quiet_workhorse: 'Quiet Workhorse · Strong Adoption',
  emerging: 'Emerging · Early Momentum',
  insufficient_data: 'Insufficient Data · Abstained',
};

const QUADRANT_SHORT: Record<QuadrantKey, string> = {
  breakout: 'Breakout',
  hype_heavy: 'Hype-Heavy',
  quiet_workhorse: 'Quiet Workhorse',
  emerging: 'Emerging',
  insufficient_data: 'Abstained',
};

function Sparkline({
  points,
  color,
  label,
  valueText,
}: {
  points: Array<{ date: string; value: number }>;
  color: string;
  label: string;
  valueText: string;
}) {
  const W = 96;
  const H = 24;
  const maxVal = points.length > 0 ? Math.max(1, ...points.map((p) => p.value)) : 1;
  const path =
    points.length >= 2
      ? points
          .map((pt, idx) => {
            const x = (idx / (points.length - 1)) * W;
            const y = H - 2 - (pt.value / maxVal) * (H - 5);
            return `${idx === 0 ? 'M' : 'L'} ${x.toFixed(1)} ${y.toFixed(1)}`;
          })
          .join(' ')
      : '';

  return (
    <div className="spark-item">
      <div className="spark-label">{label}</div>
      <div className="spark-value">{valueText}</div>
      {path ? (
        <svg className="spark-svg" viewBox={`0 0 ${W} ${H}`} aria-hidden="true">
          <path d={path} fill="none" stroke={color} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      ) : (
        <div className="spark-label" style={{ marginTop: 8 }}>No data</div>
      )}
    </div>
  );
}

export function ProjectInspector({
  project,
  allProjects,
  range,
  timeseries,
  onCompare,
}: ProjectInspectorProps) {
  const peers = useMemo(
    () =>
      allProjects
        .filter((p) => p.project_id !== project.project_id)
        .sort((a, b) => {
          const sameA = a.category === project.category ? 0 : 1;
          const sameB = b.category === project.category ? 0 : 1;
          return sameA - sameB || a.display_name.localeCompare(b.display_name);
        }),
    [allProjects, project.project_id, project.category]
  );

  const [peerId, setPeerId] = useState<string>(peers[0]?.project_id ?? '');

  const effectivePeerId = peers.some((p) => p.project_id === peerId)
    ? peerId
    : (peers[0]?.project_id ?? '');

  const series = useMemo(() => {
    if (!timeseries || timeseries.project.project_id !== project.project_id) {
      return null;
    }
    const ghStars = seriesToOrderedArray(aggregateGithubByDate(timeseries.github, 'star_count'));
    const pkgAgg = aggregatePackagesByDate(timeseries.packages);
    const pkgPoints = seriesToOrderedArray(pkgAgg.byDate);
    const socialAgg = aggregateSocialByDate(timeseries.social);
    const socialPoints = seriesToOrderedArray(socialAgg.totalByDate);

    const sum = (arr: Array<{ value: number }>) => arr.reduce((acc, item) => acc + item.value, 0);

    return {
      ghStars,
      ghStarsTotal: sum(ghStars),
      pkgPoints,
      pkgTotal: sum(pkgPoints),
      socialPoints,
      socialTotal: sum(socialPoints),
      latestDq: timeseries.data_quality[0] ?? null,
    };
  }, [timeseries, project.project_id]);

  const repoSlug = PROJECT_GITHUB_REPO[project.project_id];
  const latestDq = series?.latestDq;
  const dqRatio = toSafeNumber(latestDq?.completeness_ratio);
  const dqObserved = toSafeNumber(latestDq?.observed_value);
  const dqRef = toSafeNumber(latestDq?.reference_value);

  const dqBarClass =
    project.dq_status === 'degraded'
      ? 'mini-bar-fill mini-bar-fill-degraded'
      : project.dq_status === 'warn'
        ? 'mini-bar-fill mini-bar-fill-warn'
        : 'mini-bar-fill mini-bar-fill-adopt';

  return (
    <aside className="panel" aria-label="Selected project details">
      <div className="inspector-top">
        <div>
          <h2 className="inspector-name">{project.display_name}</h2>
          <div className="inspector-submeta">
            <span>{project.category}</span>
            {repoSlug && (
              <a
                className="repo-link"
                href={`https://github.com/${repoSlug}`}
                target="_blank"
                rel="noreferrer"
              >
                {repoSlug} ↗
              </a>
            )}
          </div>
        </div>
        <span className={`badge badge-${project.dq_status}`}>DQ: {project.dq_status}</span>
      </div>

      <div className="inspector-quadrant-line">
        <span className={`quadrant-pill quadrant-${project.quadrant}`}>
          {QUADRANT_SHORT[project.quadrant]}
        </span>
        <span>{QUADRANT_LABELS[project.quadrant]}</span>
      </div>

      {/* Momentum Percentiles */}
      <div className="inspector-meta">
        <div className="metric-box">
          <div className="metric-label">Hype Percentile ({range})</div>
          <div className={`metric-val ${project.hype_score === null ? 'metric-val-muted' : ''}`}>
            {project.hype_score !== null ? project.hype_score.toFixed(1) : 'Abstained'}
          </div>
          <div className="mini-bar-track">
            <div
              className="mini-bar-fill"
              style={{ width: `${project.hype_score ?? 0}%` }}
            />
          </div>
        </div>

        <div className="metric-box">
          <div className="metric-label">Adoption Percentile ({range})</div>
          <div className={`metric-val ${project.adoption_score === null ? 'metric-val-muted' : ''}`}>
            {project.adoption_score !== null ? project.adoption_score.toFixed(1) : 'Abstained'}
          </div>
          <div className="mini-bar-track">
            <div
              className="mini-bar-fill mini-bar-fill-adopt"
              style={{ width: `${project.adoption_score ?? 0}%` }}
            />
          </div>
        </div>
      </div>

      {/* Window Activity Sparklines */}
      <div className="sparkline-grid" aria-label={`${range} activity sparklines`}>
        <Sparkline
          label={`GH Stars (${range})`}
          valueText={series ? formatCompactNumber(series.ghStarsTotal) : '—'}
          points={series?.ghStars ?? []}
          color="hsl(196, 84%, 28%)"
        />
        <Sparkline
          label={`Pkg / Docker (${range})`}
          valueText={
            series && series.pkgPoints.length > 0
              ? formatCompactNumber(series.pkgTotal)
              : '—'
          }
          points={series?.pkgPoints ?? []}
          color="hsl(156, 52%, 38%)"
        />
        <Sparkline
          label={`Mentions (${range})`}
          valueText={
            series && series.socialPoints.length > 0
              ? formatCompactNumber(series.socialTotal)
              : '—'
          }
          points={series?.socialPoints ?? []}
          color="hsl(14, 76%, 48%)"
        />
      </div>

      {/* Separated Independent Trust & Data Quality */}
      <div className="section-divider">
        <div className="trust-heading-row">
          <span className="section-eyebrow">Independent Trust &amp; DQ</span>
          <span className="trust-note-inline">Not blended into Hype/Adoption</span>
        </div>

        <div className="trust-list">
          <div className="trust-item-stack">
            <div className="trust-item">
              <span>OpenSSF Scorecard</span>
              <span className="mono" style={{ fontWeight: 600 }}>
                {project.scorecard_score !== null
                  ? `${project.scorecard_score.toFixed(1)} / 10`
                  : 'Unmeasured'}
              </span>
            </div>
            {project.scorecard_score !== null && (
              <div className="mini-bar-track">
                <div
                  className="mini-bar-fill mini-bar-fill-scorecard"
                  style={{ width: `${Math.min(100, project.scorecard_score * 10)}%` }}
                />
              </div>
            )}
          </div>

          <div className="trust-item">
            <span>Open Advisories (deps.dev)</span>
            <span
              className={`badge ${
                project.open_advisories === null
                  ? 'badge-inconclusive'
                  : project.open_advisories === 0
                    ? 'badge-ok'
                    : 'badge-warn'
              } mono`}
            >
              {project.open_advisories !== null ? `${project.open_advisories} open` : 'Unmeasured'}
            </span>
          </div>

          <div className="trust-item-stack">
            <div className="trust-item">
              <span>GitHub Data Coverage (days)</span>
              <span className="mono" style={{ fontSize: 11.5, fontWeight: 600 }}>
                {dqRatio !== null && dqObserved !== null && dqRef !== null && dqRef > 0
                  ? `${dqObserved}/${dqRef} · ${Math.round(dqRatio * 100)}%`
                  : project.dq_status}
              </span>
            </div>
            {dqRatio !== null && (
              <div className="mini-bar-track">
                <div
                  className={dqBarClass}
                  style={{ width: `${Math.min(100, Math.round(dqRatio * 100))}%` }}
                />
              </div>
            )}
            {latestDq?.notes && (
              <div
                className={`audit-callout ${
                  project.dq_status === 'warn'
                    ? 'audit-callout-warn'
                    : project.dq_status === 'degraded'
                      ? 'audit-callout-degraded'
                      : ''
                }`}
              >
                {latestDq.notes}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Head-to-Head Compare Bar */}
      <div className="compare-bar-inline">
        <label htmlFor="inspector-peer-select" className="metric-label">
          Compare {project.display_name} against:
        </label>
        <div className="compare-peer-row">
          <select
            id="inspector-peer-select"
            className="select-compact"
            value={effectivePeerId}
            onChange={(e) => setPeerId(e.target.value)}
          >
            {peers.map((p) => (
              <option key={p.project_id} value={p.project_id}>
                {p.display_name} ({p.category})
              </option>
            ))}
          </select>
          <button
            id="inspect-compare-btn"
            type="button"
            className="primary-action"
            disabled={!effectivePeerId}
            onClick={() => {
              if (effectivePeerId) onCompare(project.project_id, effectivePeerId);
            }}
          >
            Compare →
          </button>
        </div>
      </div>
    </aside>
  );
}
