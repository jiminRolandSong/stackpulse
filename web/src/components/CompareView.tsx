import type { ComparePayload, ProjectPoint, RangeKey } from '../types';

interface CompareViewProps {
  allProjects: ProjectPoint[];
  leftId: string;
  rightId: string;
  range: RangeKey;
  payload: ComparePayload | null;
  onChangeLeft: (id: string) => void;
  onChangeRight: (id: string) => void;
  onChangeRange: (r: RangeKey) => void;
}

interface MiniSeriesProps {
  title: string;
  unit: string;
  leftName: string;
  rightName: string;
  leftValues: number[];
  rightValues: number[];
}

function DualLineChart({ title, unit, leftName, rightName, leftValues, rightValues }: MiniSeriesProps) {
  const W = 340;
  const H = 160;
  const padL = 42;
  const padR = 14;
  const padT = 16;
  const padB = 24;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const maxVal = Math.max(1, ...leftValues, ...rightValues);
  const count = Math.max(2, leftValues.length, rightValues.length);

  const toPath = (vals: number[]) =>
    vals
      .map((v, i) => {
        const x = padL + (i / (count - 1)) * plotW;
        const y = padT + plotH - (v / maxVal) * plotH;
        return `${i === 0 ? 'M' : 'L'} ${x.toFixed(1)} ${y.toFixed(1)}`;
      })
      .join(' ');

  const fmt = (n: number) => (n >= 1_000_000 ? `${(n / 1_000_000).toFixed(1)}M` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : `${Math.round(n)}`);
  const sum = (arr: number[]) => arr.reduce((a, b) => a + b, 0);

  return (
    <div className="panel">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 }}>
        <h3 style={{ fontSize: 15 }}>{title}</h3>
        <span className="mono" style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>{unit}</span>
      </div>
      <div style={{ display: 'flex', gap: 14, marginTop: 8, fontSize: 12 }}>
        <span style={{ color: 'var(--accent-primary)', fontWeight: 600 }}>
          ● {leftName}: <span className="mono">{fmt(sum(leftValues))}</span>
        </span>
        <span style={{ color: 'var(--accent-secondary)', fontWeight: 600 }}>
          ● {rightName}: <span className="mono">{fmt(sum(rightValues))}</span>
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto', marginTop: 10, display: 'block' }}>
        {[0, 0.5, 1].map((t) => {
          const y = padT + plotH - t * plotH;
          return (
            <g key={t}>
              <line x1={padL} y1={y} x2={W - padR} y2={y} stroke="hsl(36, 14%, 88%)" strokeDasharray="3,3" />
              <text x={padL - 6} y={y + 4} textAnchor="end" fontSize="10.5" fill="hsl(215, 11%, 52%)" className="mono">
                {fmt(maxVal * t)}
              </text>
            </g>
          );
        })}
        {leftValues.length > 0 && (
          <path d={toPath(leftValues)} fill="none" stroke="hsl(196, 84%, 29%)" strokeWidth="2.2" />
        )}
        {rightValues.length > 0 && (
          <path d={toPath(rightValues)} fill="none" stroke="hsl(16, 74%, 48%)" strokeWidth="2.2" />
        )}
      </svg>
    </div>
  );
}

export function CompareView({
  allProjects,
  leftId,
  rightId,
  range,
  payload,
  onChangeLeft,
  onChangeRight,
  onChangeRange,
}: CompareViewProps) {
  const leftMeta = allProjects.find((p) => p.project_id === leftId);
  const rightMeta = allProjects.find((p) => p.project_id === rightId);

  const leftStars = payload?.left.github.map((g) => g.star_count) ?? [];
  const rightStars = payload?.right.github.map((g) => g.star_count) ?? [];
  const leftDl = payload?.left.packages.map((p) => p.downloads_daily ?? 0) ?? [];
  const rightDl = payload?.right.packages.map((p) => p.downloads_daily ?? 0) ?? [];
  const leftSocial = payload?.left.social.map((s) => s.mentions) ?? [];
  const rightSocial = payload?.right.social.map((s) => s.mentions) ?? [];

  return (
    <section aria-label="Head to head project comparison">
      <div className="page-header">
        <div>
          <h1>Head-to-Head Stack Comparison</h1>
          <p className="page-subtitle">
            Compare engineering activity, real package/container adoption, and Bluesky + HN discourse side-by-side without hiding upstream data quality warnings.
          </p>
        </div>
        <div className="filter-pills">
          {(['7d', '30d', '90d'] as RangeKey[]).map((r) => (
            <button
              key={r}
              id={`compare-range-${r}`}
              className="pill-btn mono"
              data-active={range === r}
              onClick={() => onChangeRange(r)}
            >
              {r}
            </button>
          ))}
        </div>
      </div>

      <div className="compare-controls">
        <select
          id="compare-select-left"
          className="select-input"
          value={leftId}
          onChange={(e) => onChangeLeft(e.target.value)}
        >
          {allProjects.map((p) => (
            <option key={p.project_id} value={p.project_id} disabled={p.project_id === rightId}>
              {p.display_name} ({p.category})
            </option>
          ))}
        </select>
        <span className="mono" style={{ color: 'var(--ink-muted)', fontWeight: 600 }}>vs</span>
        <select
          id="compare-select-right"
          className="select-input"
          value={rightId}
          onChange={(e) => onChangeRight(e.target.value)}
        >
          {allProjects.map((p) => (
            <option key={p.project_id} value={p.project_id} disabled={p.project_id === leftId}>
              {p.display_name} ({p.category})
            </option>
          ))}
        </select>
      </div>

      {/* Side-by-side Trust & Data Quality cards */}
      <div className="compare-grid">
        {[
          { meta: leftMeta, side: payload?.left, color: 'var(--accent-primary)' },
          { meta: rightMeta, side: payload?.right, color: 'var(--accent-secondary)' },
        ].map(({ meta, side, color }, idx) => {
          const dq = side?.data_quality[0];
          const dqStatus = dq?.status ?? meta?.dq_status ?? 'inconclusive';
          return (
            <div key={idx} className="panel">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span style={{ width: 10, height: 10, borderRadius: '50%', background: color, display: 'inline-block' }} />
                  <h2 style={{ fontSize: 19 }}>{meta?.display_name ?? side?.project.display_name}</h2>
                </div>
                <span className={`badge badge-${dqStatus}`}>GH Archive DQ: {dqStatus}</span>
              </div>

              <div className="inspector-meta">
                <div className="metric-box">
                  <div className="metric-label">OpenSSF Scorecard</div>
                  <div className="metric-val">{meta?.scorecard_score !== null && meta?.scorecard_score !== undefined ? `${meta.scorecard_score.toFixed(1)}/10` : '—'}</div>
                </div>
                <div className="metric-box">
                  <div className="metric-label">Open Advisories (deps.dev)</div>
                  <div className="metric-val">{meta?.open_advisories !== null && meta?.open_advisories !== undefined ? meta.open_advisories : '—'}</div>
                </div>
              </div>

              {dq?.notes && (
                <p style={{ marginTop: 12, marginBottom: 0, fontSize: 12.5, color: 'var(--ink-secondary)' }}>
                  <strong>Audit Note:</strong> {dq.notes}
                </p>
              )}
            </div>
          );
        })}
      </div>

      {/* Synchronized 3-layer chart stack */}
      <div className="chart-stack">
        <DualLineChart
          title="1. Engineering Activity"
          unit="GH Archive stars / day"
          leftName={leftMeta?.display_name ?? leftId}
          rightName={rightMeta?.display_name ?? rightId}
          leftValues={leftStars}
          rightValues={rightStars}
        />
        <DualLineChart
          title="2. Actual Adoption"
          unit="PyPI / npm / Docker / day"
          leftName={leftMeta?.display_name ?? leftId}
          rightName={rightMeta?.display_name ?? rightId}
          leftValues={leftDl}
          rightValues={rightDl}
        />
        <DualLineChart
          title="3. Live Discourse"
          unit="High-conf mentions / day"
          leftName={leftMeta?.display_name ?? leftId}
          rightName={rightMeta?.display_name ?? rightId}
          leftValues={leftSocial}
          rightValues={rightSocial}
        />
      </div>
    </section>
  );
}
