import { useMemo, useState } from 'react';
import type { MouseEvent, ReactNode } from 'react';
import { PROJECT_GITHUB_REPO } from '../sampleData';
import type { ComparePayload, GithubMetricKey, ProjectPoint, QuadrantKey, RangeKey } from '../types';
import {
  aggregateGithubByDate,
  aggregatePackagesByDate,
  aggregateSocialByDate,
  alignDualSeries,
  formatCompactNumber,
  formatShortDate,
  toSafeNumber,
} from '../utils/series';

interface CompareViewProps {
  allProjects: ProjectPoint[];
  leftId: string;
  rightId: string;
  range: RangeKey;
  payload: ComparePayload | null;
  presetPairs: ReadonlyArray<readonly [string, string, string]>;
  onChangeLeft: (id: string) => void;
  onChangeRight: (id: string) => void;
  onSwap: () => void;
  onSelectPair: (a: string, b: string) => void;
  onChangeRange: (r: RangeKey) => void;
}

const QUADRANT_SHORT: Record<QuadrantKey, string> = {
  breakout: 'Breakout',
  hype_heavy: 'Hype-Heavy',
  quiet_workhorse: 'Quiet Workhorse',
  emerging: 'Emerging',
  insufficient_data: 'Abstained',
};

const GITHUB_METRICS: Array<{ key: GithubMetricKey; label: string; unit: string }> = [
  { key: 'star_count', label: 'Stars', unit: 'GH Archive stars / day' },
  { key: 'unique_contributors', label: 'Contributors', unit: 'unique contributors / day' },
  { key: 'code_event_count', label: 'Code Events', unit: 'commits & PR events / day' },
];

interface DualLineChartProps {
  chartId: string;
  title: string;
  unit: string;
  subnote?: string;
  leftName: string;
  rightName: string;
  dates: string[];
  leftValues: Array<number | null>;
  rightValues: Array<number | null>;
  leftSplitNote?: (date: string) => string | null;
  rightSplitNote?: (date: string) => string | null;
  headerExtra?: ReactNode;
}

function buildSegmentedPath(
  values: Array<number | null>,
  toX: (i: number) => number,
  toY: (v: number) => number
): string {
  let d = '';
  let penDown = false;
  for (let i = 0; i < values.length; i += 1) {
    const val = values[i];
    if (val === null) {
      penDown = false;
      continue;
    }
    const x = toX(i).toFixed(1);
    const y = toY(val).toFixed(1);
    d += penDown ? ` L ${x} ${y}` : `${d ? ' ' : ''}M ${x} ${y}`;
    penDown = true;
  }
  return d;
}

function buildAreaPath(
  values: Array<number | null>,
  toX: (i: number) => number,
  toY: (v: number) => number,
  baseY: number
): string {
  let d = '';
  let startIdx: number | null = null;
  const flush = (endIdx: number) => {
    if (startIdx === null || endIdx <= startIdx) return;
    const xStart = toX(startIdx).toFixed(1);
    const xEnd = toX(endIdx).toFixed(1);
    let seg = `M ${xStart} ${baseY.toFixed(1)}`;
    for (let j = startIdx; j <= endIdx; j += 1) {
      seg += ` L ${toX(j).toFixed(1)} ${toY(values[j] as number).toFixed(1)}`;
    }
    seg += ` L ${xEnd} ${baseY.toFixed(1)} Z`;
    d += d ? ` ${seg}` : seg;
  };

  for (let i = 0; i < values.length; i += 1) {
    if (values[i] !== null) {
      if (startIdx === null) startIdx = i;
    } else if (startIdx !== null) {
      flush(i - 1);
      startIdx = null;
    }
  }
  if (startIdx !== null) flush(values.length - 1);
  return d;
}

function DualLineChart({
  chartId,
  title,
  unit,
  subnote,
  leftName,
  rightName,
  dates,
  leftValues,
  rightValues,
  leftSplitNote,
  rightSplitNote,
  headerExtra,
}: DualLineChartProps) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const W = 380;
  const H = 190;
  const padL = 46;
  const padR = 14;
  const padT = 16;
  const padB = 28;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;
  const baseY = padT + plotH;

  const nonNullLeft = leftValues.filter((v): v is number => v !== null);
  const nonNullRight = rightValues.filter((v): v is number => v !== null);
  const hasAnyData = nonNullLeft.length > 0 || nonNullRight.length > 0;

  const maxVal = Math.max(1, ...nonNullLeft, ...nonNullRight);
  const count = Math.max(2, dates.length);
  const toX = (i: number) => (dates.length <= 1 ? padL + plotW / 2 : padL + (i / (count - 1)) * plotW);
  const toY = (v: number) => baseY - (v / maxVal) * plotH;

  const sum = (arr: number[]) => arr.reduce((a, b) => a + b, 0);

  const handleMouseMove = (e: MouseEvent<SVGSVGElement>) => {
    if (dates.length === 0) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const relX = ((e.clientX - rect.left) / rect.width) * W;
    const clamped = Math.max(padL, Math.min(W - padR, relX));
    const ratio = (clamped - padL) / plotW;
    const idx = Math.round(ratio * (dates.length - 1));
    setHoverIdx(Math.max(0, Math.min(dates.length - 1, idx)));
  };

  const xTicks = useMemo(() => {
    if (dates.length === 0) return [];
    if (dates.length === 1) return [{ idx: 0, label: formatShortDate(dates[0]) }];
    const mid = Math.floor((dates.length - 1) / 2);
    const items = [
      { idx: 0, label: formatShortDate(dates[0]) },
      ...(dates.length >= 4 ? [{ idx: mid, label: formatShortDate(dates[mid]) }] : []),
      { idx: dates.length - 1, label: formatShortDate(dates[dates.length - 1]) },
    ];
    return items;
  }, [dates]);

  const hoverDate = hoverIdx !== null ? dates[hoverIdx] : null;
  const hoverLeftVal = hoverIdx !== null ? leftValues[hoverIdx] : null;
  const hoverRightVal = hoverIdx !== null ? rightValues[hoverIdx] : null;
  const hoverX = hoverIdx !== null ? toX(hoverIdx) : 0;
  const tooltipOnLeft = hoverIdx !== null && hoverIdx > dates.length * 0.55;

  return (
    <div className="panel chart-card" id={chartId}>
      <div className="chart-card-head">
        <h3 style={{ fontSize: 15 }}>{title}</h3>
        <span className="chart-unit">{unit}</span>
      </div>

      <div className="chart-controls-slot">
        {headerExtra ?? <span className="chart-subnote-inline">{subnote ?? ''}</span>}
      </div>

      <div className="chart-legend-row">
        <span className="chart-legend-left">
          ● {leftName}: <span className="mono">{formatCompactNumber(sum(nonNullLeft))}</span>
        </span>
        <span className="chart-legend-right">
          ● {rightName}: <span className="mono">{formatCompactNumber(sum(nonNullRight))}</span>
        </span>
      </div>

      {!hasAnyData ? (
        <div className="chart-empty">
          No observations recorded for either project in this window (honest abstention).
        </div>
      ) : (
        <div className="chart-stage">
          <svg
            viewBox={`0 0 ${W} ${H}`}
            className="dual-chart-svg"
            onMouseMove={handleMouseMove}
            onMouseLeave={() => setHoverIdx(null)}
            role="img"
            aria-label={`${title} comparing ${leftName} and ${rightName}`}
          >
            {/* Horizontal grid & Y ticks */}
            {[0, 0.5, 1].map((t) => {
              const y = baseY - t * plotH;
              return (
                <g key={t}>
                  <line
                    x1={padL}
                    y1={y}
                    x2={W - padR}
                    y2={y}
                    stroke="hsl(36, 15%, 88%)"
                    strokeDasharray={t === 0 ? undefined : '3,3'}
                  />
                  <text
                    x={padL - 7}
                    y={y + 4}
                    textAnchor="end"
                    fontSize="10"
                    fill="hsl(215, 11%, 48%)"
                    className="mono"
                  >
                    {formatCompactNumber(maxVal * t)}
                  </text>
                </g>
              );
            })}

            {/* Area fills */}
            <path
              d={buildAreaPath(leftValues, toX, toY, baseY)}
              fill="hsl(196, 84%, 28%)"
              opacity="0.06"
            />
            <path
              d={buildAreaPath(rightValues, toX, toY, baseY)}
              fill="hsl(14, 76%, 48%)"
              opacity="0.05"
            />

            {/* Lines */}
            <path
              d={buildSegmentedPath(leftValues, toX, toY)}
              fill="none"
              stroke="hsl(196, 84%, 28%)"
              strokeWidth="2.1"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            <path
              d={buildSegmentedPath(rightValues, toX, toY)}
              fill="none"
              stroke="hsl(14, 76%, 48%)"
              strokeWidth="2.1"
              strokeLinecap="round"
              strokeLinejoin="round"
            />

            {/* X-axis date ticks */}
            {xTicks.map((tick, i) => (
              <text
                key={`${tick.idx}-${i}`}
                x={toX(tick.idx)}
                y={H - 8}
                textAnchor={i === 0 ? 'start' : i === xTicks.length - 1 ? 'end' : 'middle'}
                fontSize="10"
                fill="hsl(215, 11%, 48%)"
                className="mono"
              >
                {tick.label}
              </text>
            ))}

            {/* Hover crosshair & point markers */}
            {hoverIdx !== null && (
              <g style={{ pointerEvents: 'none' }}>
                <line
                  x1={hoverX}
                  y1={padT}
                  x2={hoverX}
                  y2={baseY}
                  stroke="hsl(216, 26%, 24%)"
                  strokeWidth="1"
                  strokeDasharray="3,2"
                  opacity="0.45"
                />
                {hoverLeftVal !== null && (
                  <circle
                    cx={hoverX}
                    cy={toY(hoverLeftVal)}
                    r={4}
                    fill="hsl(196, 84%, 28%)"
                    stroke="#ffffff"
                    strokeWidth="1.5"
                  />
                )}
                {hoverRightVal !== null && (
                  <circle
                    cx={hoverX}
                    cy={toY(hoverRightVal)}
                    r={4}
                    fill="hsl(14, 76%, 48%)"
                    stroke="#ffffff"
                    strokeWidth="1.5"
                  />
                )}
              </g>
            )}
          </svg>

          {hoverDate && (
            <div
              className="chart-tooltip"
              style={tooltipOnLeft ? { left: 10 } : { right: 10 }}
              role="tooltip"
            >
              <div className="chart-tooltip-date">{formatShortDate(hoverDate)} ({hoverDate})</div>
              <div className="chart-tooltip-row">
                <span className="chart-legend-left">● {leftName}</span>
                <span className="mono" style={{ fontWeight: 600 }}>
                  {hoverLeftVal !== null ? formatCompactNumber(hoverLeftVal) : '—'}
                </span>
              </div>
              {leftSplitNote?.(hoverDate) && (
                <div className="chart-tooltip-split">{leftSplitNote(hoverDate)}</div>
              )}
              <div className="chart-tooltip-row" style={{ marginTop: 3 }}>
                <span className="chart-legend-right">● {rightName}</span>
                <span className="mono" style={{ fontWeight: 600 }}>
                  {hoverRightVal !== null ? formatCompactNumber(hoverRightVal) : '—'}
                </span>
              </div>
              {rightSplitNote?.(hoverDate) && (
                <div className="chart-tooltip-split">{rightSplitNote(hoverDate)}</div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function CompareView({
  allProjects,
  leftId,
  rightId,
  range,
  payload,
  presetPairs,
  onChangeLeft,
  onChangeRight,
  onSwap,
  onSelectPair,
  onChangeRange,
}: CompareViewProps) {
  const [githubMetric, setGithubMetric] = useState<GithubMetricKey>('star_count');
  const [copied, setCopied] = useState(false);

  const leftMeta = allProjects.find((p) => p.project_id === leftId);
  const rightMeta = allProjects.find((p) => p.project_id === rightId);

  const activeGhMeta = GITHUB_METRICS.find((m) => m.key === githubMetric) ?? GITHUB_METRICS[0];

  const ghAligned = useMemo(() => {
    const lMap = aggregateGithubByDate(payload?.left.github ?? [], githubMetric);
    const rMap = aggregateGithubByDate(payload?.right.github ?? [], githubMetric);
    return alignDualSeries(lMap, rMap);
  }, [payload, githubMetric]);

  const pkgData = useMemo(() => {
    const lAgg = aggregatePackagesByDate(payload?.left.packages ?? []);
    const rAgg = aggregatePackagesByDate(payload?.right.packages ?? []);
    return {
      aligned: alignDualSeries(lAgg.byDate, rAgg.byDate),
      leftRegs: lAgg.registries,
      rightRegs: rAgg.registries,
    };
  }, [payload]);

  const socialData = useMemo(() => {
    const lAgg = aggregateSocialByDate(payload?.left.social ?? []);
    const rAgg = aggregateSocialByDate(payload?.right.social ?? []);
    return {
      aligned: alignDualSeries(lAgg.totalByDate, rAgg.totalByDate),
      leftSplit: (date: string) => {
        const b = lAgg.blueskyByDate.get(date);
        const h = lAgg.hnByDate.get(date);
        if (b === undefined && h === undefined) return null;
        return `Bluesky ${b ?? 0} · HN ${h ?? 0}`;
      },
      rightSplit: (date: string) => {
        const b = rAgg.blueskyByDate.get(date);
        const h = rAgg.hnByDate.get(date);
        if (b === undefined && h === undefined) return null;
        return `Bluesky ${b ?? 0} · HN ${h ?? 0}`;
      },
    };
  }, [payload]);

  const handleCopyLink = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  return (
    <section aria-label="Head to head project comparison">
      <div className="page-header">
        <div>
          <h1>1:1 Comparison</h1>
          <p className="page-subtitle">
            Aligned daily GitHub activity, package/Docker downloads, and Bluesky plus Hacker News mentions. GH Archive audits stay visible.
          </p>
        </div>
        <div className="header-actions">
          <button
            id="copy-compare-link"
            type="button"
            className="secondary-action"
            onClick={handleCopyLink}
          >
            {copied ? 'Link copied ✓' : 'Copy share link'}
          </button>
          <div className="filter-pills">
            {(['7d', '30d', '90d'] as RangeKey[]).map((r) => (
              <button
                key={r}
                id={`compare-range-${r}`}
                type="button"
                className="pill-btn mono"
                data-active={range === r}
                onClick={() => onChangeRange(r)}
              >
                {r}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="compare-controls">
        <select
          id="compare-select-left"
          aria-label="Left project"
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

        <button
          id="compare-swap-btn"
          type="button"
          className="swap-btn"
          title="Swap projects"
          aria-label="Swap left and right projects"
          onClick={onSwap}
        >
          ⇄
        </button>

        <select
          id="compare-select-right"
          aria-label="Right project"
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

      <div className="preset-bar">
        <span>Presets:</span>
        {presetPairs.map(([a, b, label]) => (
          <button
            key={label}
            type="button"
            className="preset-link"
            data-active={leftId === a && rightId === b}
            onClick={() => onSelectPair(a, b)}
          >
            {label}
          </button>
        ))}
      </div>

      {/* Side-by-side Momentum + Independent Trust & Data Quality cards */}
      <div className="compare-grid">
        {[
          { meta: leftMeta, side: payload?.left, color: 'var(--accent-primary)', id: leftId },
          { meta: rightMeta, side: payload?.right, color: 'var(--accent-secondary)', id: rightId },
        ].map(({ meta, side, color, id }) => {
          const dq = side?.data_quality[0];
          const dqStatus = dq?.status ?? meta?.dq_status ?? 'inconclusive';
          const dqRatio = toSafeNumber(dq?.completeness_ratio);
          const dqObs = toSafeNumber(dq?.observed_value);
          const dqRef = toSafeNumber(dq?.reference_value);
          const repoSlug = PROJECT_GITHUB_REPO[id];
          const barClass =
            dqStatus === 'degraded'
              ? 'mini-bar-fill mini-bar-fill-degraded'
              : dqStatus === 'warn'
                ? 'mini-bar-fill mini-bar-fill-warn'
                : 'mini-bar-fill mini-bar-fill-adopt';

          return (
            <div key={id} className="panel">
              <div className="compare-card-head">
                <div>
                  <div className="compare-card-title">
                    <span className="series-dot" style={{ backgroundColor: color }} />
                    <h2 style={{ fontSize: 19 }}>{meta?.display_name ?? side?.project.display_name ?? id}</h2>
                  </div>
                  <div className="inspector-submeta" style={{ paddingLeft: 18 }}>
                    <span>{meta?.category ?? side?.project.category}</span>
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
                <span className={`badge badge-${dqStatus}`}>GH Archive DQ: {dqStatus}</span>
              </div>

              <div className="inspector-quadrant-line">
                {meta && (
                  <span className={`quadrant-pill quadrant-${meta.quadrant}`}>
                    {QUADRANT_SHORT[meta.quadrant]}
                  </span>
                )}
                <span className="mono" style={{ fontSize: 12 }}>
                  Hype {meta?.hype_score !== null && meta?.hype_score !== undefined ? meta.hype_score.toFixed(1) : '—'} · Adoption{' '}
                  {meta?.adoption_score !== null && meta?.adoption_score !== undefined ? meta.adoption_score.toFixed(1) : '—'}
                </span>
              </div>

              <div className="section-divider">
                <div className="trust-heading-row">
                  <span className="section-eyebrow">Independent Trust &amp; Audit</span>
                  <span className="trust-note-inline">Separated from score axes</span>
                </div>

                <div className="inspector-meta" style={{ marginTop: 10 }}>
                  <div className="metric-box">
                    <div className="metric-label">OpenSSF Scorecard</div>
                    <div className="metric-val">
                      {meta?.scorecard_score !== null && meta?.scorecard_score !== undefined
                        ? `${meta.scorecard_score.toFixed(1)}/10`
                        : '—'}
                    </div>
                    {meta?.scorecard_score !== null && meta?.scorecard_score !== undefined && (
                      <div className="mini-bar-track">
                        <div
                          className="mini-bar-fill mini-bar-fill-scorecard"
                          style={{ width: `${Math.min(100, meta.scorecard_score * 10)}%` }}
                        />
                      </div>
                    )}
                  </div>
                  <div className="metric-box">
                    <div className="metric-label">Open Advisories (deps.dev)</div>
                    <div className="metric-val">
                      {meta?.open_advisories !== null && meta?.open_advisories !== undefined
                        ? meta.open_advisories
                        : '—'}
                    </div>
                    <div className="trust-note-inline" style={{ marginTop: 4 }}>
                      {meta?.open_advisories === 0 ? 'No known open advisories' : 'Advisory count'}
                    </div>
                  </div>
                </div>

                <div style={{ marginTop: 10 }}>
                  <div className="trust-item">
                    <span className="metric-label">GH Archive Completeness</span>
                    <span className="mono" style={{ fontSize: 11.5, fontWeight: 600 }}>
                      {dqRatio !== null && dqObs !== null && dqRef !== null && dqRef > 0
                        ? `${dqObs} / ${dqRef} (${Math.round(dqRatio * 100)}%)`
                        : dqStatus}
                    </span>
                  </div>
                  {dqRatio !== null && (
                    <div className="mini-bar-track">
                      <div
                        className={barClass}
                        style={{ width: `${Math.min(100, Math.round(dqRatio * 100))}%` }}
                      />
                    </div>
                  )}
                  {dq?.notes && (
                    <div
                      className={`audit-callout ${
                        dqStatus === 'warn'
                          ? 'audit-callout-warn'
                          : dqStatus === 'degraded'
                            ? 'audit-callout-degraded'
                            : ''
                      }`}
                    >
                      <strong>Audit Note:</strong> {dq.notes}
                    </div>
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Synchronized, date-aligned 3-layer chart stack */}
      <div className="chart-stack">
        <DualLineChart
          chartId="chart-engineering"
          title="1. Engineering Activity"
          unit={activeGhMeta.unit}
          leftName={leftMeta?.display_name ?? leftId}
          rightName={rightMeta?.display_name ?? rightId}
          dates={ghAligned.dates}
          leftValues={ghAligned.left}
          rightValues={ghAligned.right}
          headerExtra={
            <div className="segmented" role="group" aria-label="GitHub activity metric">
              {GITHUB_METRICS.map((m) => (
                <button
                  key={m.key}
                  id={`gh-metric-${m.key}`}
                  type="button"
                  className="segmented-btn"
                  data-active={githubMetric === m.key}
                  onClick={() => setGithubMetric(m.key)}
                >
                  {m.label}
                </button>
              ))}
            </div>
          }
        />

        <DualLineChart
          chartId="chart-adoption"
          title="2. Actual Adoption"
          unit="downloads & pulls / day"
          subnote={`Registries: ${pkgData.leftRegs.length > 0 ? pkgData.leftRegs.join(', ') : 'none'} vs ${pkgData.rightRegs.length > 0 ? pkgData.rightRegs.join(', ') : 'none'}`}
          leftName={leftMeta?.display_name ?? leftId}
          rightName={rightMeta?.display_name ?? rightId}
          dates={pkgData.aligned.dates}
          leftValues={pkgData.aligned.left}
          rightValues={pkgData.aligned.right}
        />

        <DualLineChart
          chartId="chart-discourse"
          title="3. Live Discourse"
          unit="conf >= 0.70 mentions / day"
          subnote="Aggregated Bluesky + Hacker News (hover for split)"
          leftName={leftMeta?.display_name ?? leftId}
          rightName={rightMeta?.display_name ?? rightId}
          dates={socialData.aligned.dates}
          leftValues={socialData.aligned.left}
          rightValues={socialData.aligned.right}
          leftSplitNote={socialData.leftSplit}
          rightSplitNote={socialData.rightSplit}
        />
      </div>
    </section>
  );
}
