import { useMemo, useState } from 'react';
import type { ProjectPoint, QuadrantKey } from '../types';
import { CATEGORY_COLOR, CATEGORY_LABEL } from '../utils/series';

export interface QuadrantChartProps {
  projects: ProjectPoint[];
  selectedId: string | null;
  activeCategory: string;
  onSelect: (project: ProjectPoint) => void;
  onToggleCategory: (category: string) => void;
}

const QUADRANT_SHORT: Record<QuadrantKey, string> = {
  breakout: 'Breakout',
  hype_heavy: 'Hype-Heavy',
  quiet_workhorse: 'Quiet Workhorse',
  emerging: 'Emerging',
  insufficient_data: 'Abstained',
};

interface LabelPlacement {
  projectId: string;
  x: number;
  y: number;
  textAnchor: 'start' | 'end' | 'middle';
  text: string;
  bold: boolean;
}

interface Box {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

function overlaps(a: Box, b: Box): boolean {
  return !(a.x2 + 3 < b.x1 || a.x1 - 3 > b.x2 || a.y2 + 2 < b.y1 || a.y1 - 2 > b.y2);
}

const W = 680;
const H = 430;
const PAD_L = 56;
const PAD_R = 26;
const PAD_T = 28;
const PAD_B = 48;
const PLOT_W = W - PAD_L - PAD_R;
const PLOT_H = H - PAD_T - PAD_B;

const toX = (adoption: number) => PAD_L + (adoption / 100) * PLOT_W;
const toY = (hype: number) => PAD_T + PLOT_H - (hype / 100) * PLOT_H;

export function QuadrantChart({
  projects,
  selectedId,
  activeCategory,
  onSelect,
  onToggleCategory,
}: QuadrantChartProps) {
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [hoveredCategory, setHoveredCategory] = useState<string | null>(null);
  const [labelMode, setLabelMode] = useState<'key' | 'all'>('key');

  const plottable = useMemo(
    () => projects.filter((p) => p.hype_score !== null && p.adoption_score !== null),
    [projects]
  );

  const abstained = useMemo(
    () => projects.filter((p) => p.hype_score === null || p.adoption_score === null),
    [projects]
  );

  const categoriesPresent = useMemo(() => {
    const order = ['olap', 'lakehouse', 'streaming', 'db', 'orchestration', 'ai-infra', 'observability'];
    const set = new Set(projects.map((p) => p.category));
    return order.filter((c) => set.has(c));
  }, [projects]);

  const hoveredProject = useMemo(
    () => plottable.find((p) => p.project_id === hoveredId) ?? null,
    [plottable, hoveredId]
  );

  const labels = useMemo<LabelPlacement[]>(() => {
    const occupied: Box[] = [
      // Reserve corner quadrant title zones so project labels never cover them
      { x1: PAD_L + 4, y1: PAD_T + 4, x2: PAD_L + 100, y2: PAD_T + 26 },
      { x1: W - PAD_R - 92, y1: PAD_T + 4, x2: W - PAD_R - 4, y2: PAD_T + 26 },
      { x1: PAD_L + 4, y1: PAD_T + PLOT_H - 26, x2: PAD_L + 90, y2: PAD_T + PLOT_H - 4 },
      { x1: W - PAD_R - 135, y1: PAD_T + PLOT_H - 26, x2: W - PAD_R - 4, y2: PAD_T + PLOT_H - 4 },
    ];

    const scorePriority = (p: ProjectPoint): number => {
      if (p.project_id === hoveredId) return 0;
      if (p.project_id === selectedId) return 1;
      const h = p.hype_score as number;
      const a = p.adoption_score as number;
      if (h >= 82 || a >= 90 || h <= 29 || a <= 42) return 2;
      return 3;
    };

    const candidates = plottable
      .filter((p) => {
        if (labelMode === 'all') return true;
        return scorePriority(p) <= 2;
      })
      .sort((a, b) => scorePriority(a) - scorePriority(b) || a.display_name.localeCompare(b.display_name));

    const placed: LabelPlacement[] = [];

    const shortLabel: Record<string, string> = {
      'opentelemetry-collector': 'OTel Collector',
      dlt: 'dlt',
    };

    for (const p of candidates) {
      const cx = toX(p.adoption_score as number);
      const cy = toY(p.hype_score as number);
      const rawName = shortLabel[p.project_id] ?? p.display_name;
      const text = rawName.length > 20 ? `${rawName.slice(0, 18)}…` : rawName;
      const w = text.length * 6.0 + 6;
      const h = 13;
      const force = p.project_id === hoveredId || p.project_id === selectedId;

      const offsets: Array<{ dx: number; dy: number; anchor: 'start' | 'end' | 'middle' }> = [
        { dx: 10, dy: 4, anchor: 'start' },
        { dx: -10, dy: 4, anchor: 'end' },
        { dx: 0, dy: -11, anchor: 'middle' },
        { dx: 0, dy: 19, anchor: 'middle' },
        { dx: 9, dy: -9, anchor: 'start' },
        { dx: -9, dy: -9, anchor: 'end' },
        { dx: 9, dy: 17, anchor: 'start' },
        { dx: -9, dy: 17, anchor: 'end' },
      ];

      let chosen: { x: number; y: number; anchor: 'start' | 'end' | 'middle'; box: Box } | null = null;

      for (const off of offsets) {
        const tx = cx + off.dx;
        const ty = cy + off.dy;
        const x1 = off.anchor === 'start' ? tx : off.anchor === 'end' ? tx - w : tx - w / 2;
        const x2 = x1 + w;
        const y1 = ty - h + 2;
        const y2 = ty + 2;

        if (x1 < PAD_L + 3 || x2 > W - PAD_R - 3 || y1 < PAD_T + 3 || y2 > PAD_T + PLOT_H - 3) {
          continue;
        }
        const box: Box = { x1, y1, x2, y2 };
        if (!occupied.some((b) => overlaps(b, box))) {
          chosen = { x: tx, y: ty, anchor: off.anchor, box };
          break;
        }
      }

      if (!chosen && force) {
        const anchor: 'start' | 'end' = cx > W - 150 ? 'end' : 'start';
        const tx = Math.min(W - PAD_R - 6, Math.max(PAD_L + 6, cx + (anchor === 'end' ? -10 : 10)));
        const ty = Math.min(PAD_T + PLOT_H - 6, Math.max(PAD_T + 14, cy + 4));
        const x1 = anchor === 'start' ? tx : tx - w;
        chosen = { x: tx, y: ty, anchor, box: { x1, y1: ty - h + 2, x2: x1 + w, y2: ty + 2 } };
      }

      if (chosen) {
        occupied.push(chosen.box);
        placed.push({
          projectId: p.project_id,
          x: chosen.x,
          y: chosen.y,
          textAnchor: chosen.anchor,
          text,
          bold: force,
        });
      }
    }

    return placed;
  }, [plottable, hoveredId, selectedId, labelMode]);

  const tooltipStyle = useMemo(() => {
    if (!hoveredProject) return undefined;
    const cx = toX(hoveredProject.adoption_score as number);
    const cy = toY(hoveredProject.hype_score as number);
    const leftPct = (cx / W) * 100;
    const topPct = (cy / H) * 100;
    const flipLeft = cx > W * 0.58;
    const flipUp = cy > H * 0.62;

    return {
      left: flipLeft ? `calc(${leftPct}% - 242px)` : `calc(${leftPct}% + 14px)`,
      top: flipUp ? `calc(${topPct}% - 150px)` : `calc(${topPct}% + 10px)`,
    };
  }, [hoveredProject]);

  return (
    <div className="panel">
      <div className="panel-header">
        <div>
          <h2 className="panel-title">Hype × Adoption Quadrant</h2>
        </div>
        <div className="panel-meta">
          <span className="mono">
            {plottable.length} plotted
            {abstained.length > 0 ? ` · ${abstained.length} abstained` : ''}
          </span>
          <div className="segmented" role="group" aria-label="Chart label density">
            <button
              id="labels-key"
              type="button"
              className="segmented-btn"
              data-active={labelMode === 'key'}
              onClick={() => setLabelMode('key')}
            >
              Key
            </button>
            <button
              id="labels-all"
              type="button"
              className="segmented-btn"
              data-active={labelMode === 'all'}
              onClick={() => setLabelMode('all')}
            >
              All
            </button>
          </div>
        </div>
      </div>

      <div className="quadrant-stage">
        <div className="quadrant-wrap">
          <svg
            id="hype-adoption-quadrant"
            className="quadrant-svg"
            viewBox={`0 0 ${W} ${H}`}
            role="img"
            aria-label="Hype versus Adoption scatter plot for tracked open-source infrastructure projects"
          >
            {/* Subtle quadrant shading */}
            <rect
              x={toX(50)}
              y={PAD_T}
              width={PLOT_W / 2}
              height={PLOT_H / 2}
              fill="hsl(154, 46%, 94%)"
              opacity="0.62"
            />
            <rect
              x={PAD_L}
              y={PAD_T}
              width={PLOT_W / 2}
              height={PLOT_H / 2}
              fill="hsl(38, 86%, 94%)"
              opacity="0.48"
            />
            <rect
              x={toX(50)}
              y={toY(50)}
              width={PLOT_W / 2}
              height={PLOT_H / 2}
              fill="hsl(196, 56%, 95%)"
              opacity="0.52"
            />

            {/* Subtle 25 / 75 gridlines */}
            {[25, 75].map((tick) => (
              <g key={tick}>
                <line
                  x1={toX(tick)}
                  y1={PAD_T}
                  x2={toX(tick)}
                  y2={PAD_T + PLOT_H}
                  stroke="hsl(36, 15%, 88%)"
                  strokeWidth="1"
                />
                <line
                  x1={PAD_L}
                  y1={toY(tick)}
                  x2={PAD_L + PLOT_W}
                  y2={toY(tick)}
                  stroke="hsl(36, 15%, 88%)"
                  strokeWidth="1"
                />
              </g>
            ))}

            {/* Outer plot frame & 50/50 medians */}
            <rect
              x={PAD_L}
              y={PAD_T}
              width={PLOT_W}
              height={PLOT_H}
              fill="none"
              stroke="hsl(36, 15%, 80%)"
              strokeWidth="1"
            />
            <line
              x1={toX(50)}
              y1={PAD_T}
              x2={toX(50)}
              y2={PAD_T + PLOT_H}
              stroke="hsl(34, 14%, 72%)"
              strokeDasharray="4,4"
            />
            <line
              x1={PAD_L}
              y1={toY(50)}
              x2={PAD_L + PLOT_W}
              y2={toY(50)}
              stroke="hsl(34, 14%, 72%)"
              strokeDasharray="4,4"
            />

            {/* Corner quadrant labels */}
            <text x={PAD_L + 10} y={PAD_T + 18} fontSize="10.5" fontWeight="700" fill="hsl(34, 72%, 34%)" letterSpacing="0.04em">
              HYPE-HEAVY
            </text>
            <text x={W - PAD_R - 10} y={PAD_T + 18} textAnchor="end" fontSize="10.5" fontWeight="700" fill="hsl(156, 62%, 25%)" letterSpacing="0.04em">
              BREAKOUT
            </text>
            <text x={PAD_L + 10} y={PAD_T + PLOT_H - 10} fontSize="10.5" fontWeight="700" fill="hsl(215, 11%, 48%)" letterSpacing="0.04em">
              EMERGING
            </text>
            <text x={W - PAD_R - 10} y={PAD_T + PLOT_H - 10} textAnchor="end" fontSize="10.5" fontWeight="700" fill="hsl(196, 84%, 26%)" letterSpacing="0.04em">
              QUIET WORKHORSE
            </text>

            {/* Axis ticks */}
            {[0, 25, 50, 75, 100].map((v) => (
              <g key={v}>
                <text
                  x={toX(v)}
                  y={H - 24}
                  textAnchor="middle"
                  fontSize="10.5"
                  fill="hsl(215, 11%, 48%)"
                  className="mono"
                >
                  {v}
                </text>
                <text
                  x={PAD_L - 10}
                  y={toY(v) + 4}
                  textAnchor="end"
                  fontSize="10.5"
                  fill="hsl(215, 11%, 48%)"
                  className="mono"
                >
                  {v}
                </text>
              </g>
            ))}

            <text
              x={PAD_L + PLOT_W / 2}
              y={H - 5}
              textAnchor="middle"
              fontSize="11.5"
              fontWeight="600"
              fill="hsl(215, 14%, 36%)"
            >
              Adoption Percentile (Packages + Docker Pulls + Contributors) →
            </text>
            <text
              x={15}
              y={PAD_T + PLOT_H / 2}
              textAnchor="middle"
              fontSize="11.5"
              fontWeight="600"
              fill="hsl(215, 14%, 36%)"
              transform={`rotate(-90 15 ${PAD_T + PLOT_H / 2})`}
            >
              Hype Percentile (Bluesky + HN) →
            </text>

            {/* Hover reticle crosshair */}
            {hoveredProject && (
              <g style={{ pointerEvents: 'none' }}>
                <line
                  x1={toX(hoveredProject.adoption_score as number)}
                  y1={PAD_T}
                  x2={toX(hoveredProject.adoption_score as number)}
                  y2={PAD_T + PLOT_H}
                  stroke="hsl(216, 26%, 24%)"
                  strokeWidth="1"
                  strokeDasharray="3,3"
                  opacity="0.32"
                />
                <line
                  x1={PAD_L}
                  y1={toY(hoveredProject.hype_score as number)}
                  x2={PAD_L + PLOT_W}
                  y2={toY(hoveredProject.hype_score as number)}
                  stroke="hsl(216, 26%, 24%)"
                  strokeWidth="1"
                  strokeDasharray="3,3"
                  opacity="0.32"
                />
              </g>
            )}

            {/* Project points */}
            {plottable.map((p) => {
              const cx = toX(p.adoption_score as number);
              const cy = toY(p.hype_score as number);
              const isSelected = p.project_id === selectedId;
              const isHovered = p.project_id === hoveredId;
              const fill = CATEGORY_COLOR[p.category] ?? 'hsl(196, 84%, 28%)';
              const dimmed =
                (hoveredCategory !== null && p.category !== hoveredCategory) ||
                (hoveredCategory === null && selectedId !== null && !isSelected && !isHovered && hoveredId !== null);

              const r = isHovered ? 8 : isSelected ? 7.5 : 5.5;

              return (
                <g
                  key={p.project_id}
                  className="quadrant-node"
                  role="button"
                  tabIndex={0}
                  aria-label={`${p.display_name}: Hype ${p.hype_score}, Adoption ${p.adoption_score}, DQ ${p.dq_status}`}
                  onClick={() => onSelect(p)}
                  onMouseEnter={() => setHoveredId(p.project_id)}
                  onMouseLeave={() => setHoveredId((prev) => (prev === p.project_id ? null : prev))}
                  onFocus={() => setHoveredId(p.project_id)}
                  onBlur={() => setHoveredId((prev) => (prev === p.project_id ? null : prev))}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      onSelect(p);
                    }
                  }}
                >
                  {/* DQ caveat outer ring (independent of coordinates) */}
                  {p.dq_status === 'warn' && (
                    <circle
                      cx={cx}
                      cy={cy}
                      r={r + 3.5}
                      fill="none"
                      stroke="hsl(36, 84%, 48%)"
                      strokeWidth="1.6"
                      opacity={dimmed ? 0.25 : 0.9}
                    />
                  )}
                  {p.dq_status === 'degraded' && (
                    <circle
                      cx={cx}
                      cy={cy}
                      r={r + 4}
                      fill="none"
                      stroke="hsl(4, 70%, 52%)"
                      strokeWidth="1.7"
                      strokeDasharray="2.5,2"
                      opacity={dimmed ? 0.25 : 0.95}
                    />
                  )}

                  {isSelected && (
                    <circle
                      cx={cx}
                      cy={cy}
                      r={13}
                      fill="none"
                      stroke={fill}
                      strokeWidth="1.5"
                      opacity="0.4"
                    />
                  )}

                  <circle
                    className="quadrant-dot"
                    cx={cx}
                    cy={cy}
                    r={r}
                    fill={fill}
                    stroke="#ffffff"
                    strokeWidth="1.6"
                    opacity={dimmed ? 0.22 : isSelected || isHovered ? 1 : 0.88}
                  />
                </g>
              );
            })}

            {/* Collision-aware labels */}
            {labels.map((lbl) => (
              <text
                key={lbl.projectId}
                x={lbl.x}
                y={lbl.y}
                textAnchor={lbl.textAnchor}
                fontSize={lbl.bold ? '11.5' : '10.5'}
                fontWeight={lbl.bold ? '700' : '500'}
                fill="hsl(216, 26%, 14%)"
                stroke="#ffffff"
                strokeWidth="3"
                paintOrder="stroke fill"
                style={{ pointerEvents: 'none' }}
              >
                {lbl.text}
              </text>
            ))}
          </svg>
        </div>

        {/* Floating HTML Tooltip */}
        {hoveredProject && tooltipStyle && (
          <div className="quadrant-tooltip" style={tooltipStyle} role="tooltip">
            <div className="tooltip-header">
              <span className="tooltip-title">{hoveredProject.display_name}</span>
              <span className="tooltip-cat">{hoveredProject.category}</span>
            </div>
            <div className="tooltip-metrics">
              <div className="tooltip-kv">
                <span className="tooltip-k">Hype</span>
                <span className="tooltip-v">{hoveredProject.hype_score?.toFixed(1) ?? '—'}</span>
              </div>
              <div className="tooltip-kv">
                <span className="tooltip-k">Adoption</span>
                <span className="tooltip-v">{hoveredProject.adoption_score?.toFixed(1) ?? '—'}</span>
              </div>
              <div className="tooltip-kv">
                <span className="tooltip-k">Scorecard</span>
                <span className="tooltip-v">
                  {hoveredProject.scorecard_score !== null ? `${hoveredProject.scorecard_score.toFixed(1)}/10` : '—'}
                </span>
              </div>
              <div className="tooltip-kv">
                <span className="tooltip-k">Advisories</span>
                <span className="tooltip-v">
                  {hoveredProject.open_advisories !== null ? hoveredProject.open_advisories : '—'}
                </span>
              </div>
            </div>
            <div className="tooltip-footer">
              <span>{QUADRANT_SHORT[hoveredProject.quadrant]}</span>
              <span className={`badge badge-${hoveredProject.dq_status}`}>DQ: {hoveredProject.dq_status}</span>
            </div>
          </div>
        )}
      </div>

      {/* Category legend & DQ ring key */}
      <div className="quadrant-legend">
        <div className="legend-items" role="group" aria-label="Category color legend">
          {categoriesPresent.map((cat) => (
            <button
              key={cat}
              type="button"
              className="legend-chip"
              data-active={activeCategory === cat}
              onMouseEnter={() => setHoveredCategory(cat)}
              onMouseLeave={() => setHoveredCategory(null)}
              onClick={() => onToggleCategory(cat)}
            >
              <span
                className="legend-swatch"
                style={{ backgroundColor: CATEGORY_COLOR[cat] ?? 'var(--accent-primary)' }}
              />
              <span>{CATEGORY_LABEL[cat] ?? cat}</span>
            </button>
          ))}
        </div>
        <div className="dq-ring-legend" aria-label="Data quality ring key">
          <span className="dq-ring-item">
            <span className="ring-sample" /> DQ warn
          </span>
          <span className="dq-ring-item">
            <span className="ring-sample ring-sample-degraded" /> DQ degraded
          </span>
        </div>
      </div>

      {/* Honest Abstention Tray */}
      {abstained.length > 0 && (
        <div className="abstained-tray" aria-label="Abstained projects with insufficient signal">
          <span className="abstained-label">Insufficient data:</span>
          {abstained.map((p) => (
            <button
              key={p.project_id}
              id={`abstained-${p.project_id}`}
              type="button"
              className="abstained-pill"
              data-selected={p.project_id === selectedId}
              onClick={() => onSelect(p)}
            >
              {p.display_name} · {p.hype_score === null && p.adoption_score === null ? 'No Hype or Adoption score' : p.hype_score === null ? 'No Hype score' : 'No Adoption score'}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
