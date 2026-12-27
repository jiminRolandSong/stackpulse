import type { ProjectPoint } from '../types';

interface QuadrantChartProps {
  projects: ProjectPoint[];
  selectedId: string | null;
  onSelect: (project: ProjectPoint) => void;
}

const CATEGORY_COLOR: Record<string, string> = {
  olap: 'hsl(196, 84%, 29%)',
  lakehouse: 'hsl(158, 62%, 30%)',
  streaming: 'hsl(16, 74%, 48%)',
  db: 'hsl(220, 62%, 38%)',
  orchestration: 'hsl(35, 84%, 38%)',
  'ai-infra': 'hsl(344, 62%, 44%)',
  observability: 'hsl(204, 28%, 42%)',
};

export function QuadrantChart({ projects, selectedId, onSelect }: QuadrantChartProps) {
  const W = 640;
  const H = 400;
  const padL = 56;
  const padR = 26;
  const padT = 26;
  const padB = 46;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const toX = (adoption: number) => padL + (adoption / 100) * plotW;
  const toY = (hype: number) => padT + plotH - (hype / 100) * plotH;

  const plottable = projects.filter((p) => p.hype_score !== null && p.adoption_score !== null);

  return (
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
          y={padT}
          width={plotW / 2}
          height={plotH / 2}
          fill="hsl(156, 48%, 94%)"
          opacity="0.55"
        />
        <rect
          x={padL}
          y={padT}
          width={plotW / 2}
          height={plotH / 2}
          fill="hsl(38, 86%, 94%)"
          opacity="0.45"
        />

        {/* Outer border & midline crosshairs */}
        <rect
          x={padL}
          y={padT}
          width={plotW}
          height={plotH}
          fill="none"
          stroke="hsl(36, 14%, 82%)"
          strokeWidth="1"
        />
        <line
          x1={toX(50)}
          y1={padT}
          x2={toX(50)}
          y2={padT + plotH}
          stroke="hsl(36, 14%, 76%)"
          strokeDasharray="4,4"
        />
        <line
          x1={padL}
          y1={toY(50)}
          x2={padL + plotW}
          y2={toY(50)}
          stroke="hsl(36, 14%, 76%)"
          strokeDasharray="4,4"
        />

        {/* Quadrant corner labels */}
        <text x={padL + 10} y={padT + 18} fontSize="11" fontWeight="600" fill="hsl(35, 70%, 34%)">
          HYPE-HEAVY
        </text>
        <text x={W - padR - 10} y={padT + 18} textAnchor="end" fontSize="11" fontWeight="600" fill="hsl(156, 62%, 26%)">
          BREAKOUT
        </text>
        <text x={padL + 10} y={padT + plotH - 10} fontSize="11" fontWeight="600" fill="hsl(215, 11%, 52%)">
          EMERGING
        </text>
        <text x={W - padR - 10} y={padT + plotH - 10} textAnchor="end" fontSize="11" fontWeight="600" fill="hsl(196, 84%, 29%)">
          QUIET WORKHORSE
        </text>

        {/* Axis labels */}
        {[0, 25, 50, 75, 100].map((v) => (
          <g key={v}>
            <text
              x={toX(v)}
              y={H - 22}
              textAnchor="middle"
              fontSize="11"
              fill="hsl(215, 11%, 52%)"
              className="mono"
            >
              {v}
            </text>
            <text
              x={padL - 10}
              y={toY(v) + 4}
              textAnchor="end"
              fontSize="11"
              fill="hsl(215, 11%, 52%)"
              className="mono"
            >
              {v}
            </text>
          </g>
        ))}

        <text
          x={padL + plotW / 2}
          y={H - 4}
          textAnchor="middle"
          fontSize="11.5"
          fontWeight="600"
          fill="hsl(215, 14%, 38%)"
        >
          Adoption Score (Packages + Docker Pulls + Contributors) →
        </text>
        <text
          x={14}
          y={padT + plotH / 2}
          textAnchor="middle"
          fontSize="11.5"
          fontWeight="600"
          fill="hsl(215, 14%, 38%)"
          transform={`rotate(-90 14 ${padT + plotH / 2})`}
        >
          Hype Score (Bluesky + HN) →
        </text>

        {/* Project points */}
        {plottable.map((p) => {
          const cx = toX(p.adoption_score as number);
          const cy = toY(p.hype_score as number);
          const isSelected = p.project_id === selectedId;
          const fill = CATEGORY_COLOR[p.category] ?? 'hsl(196, 84%, 29%)';

          return (
            <g key={p.project_id} onClick={() => onSelect(p)}>
              {isSelected && (
                <circle
                  cx={cx}
                  cy={cy}
                  r={12}
                  fill="none"
                  stroke={fill}
                  strokeWidth="1.5"
                  opacity="0.45"
                />
              )}
              <circle
                className="quadrant-dot"
                cx={cx}
                cy={cy}
                r={isSelected ? 7.5 : 5.5}
                fill={fill}
                stroke="#ffffff"
                strokeWidth="1.6"
                opacity={selectedId && !isSelected ? 0.72 : 0.96}
              >
                <title>
                  {p.display_name} — Hype {p.hype_score}, Adoption {p.adoption_score} (DQ: {p.dq_status})
                </title>
              </circle>
              {(isSelected || (p.hype_score as number) > 82 || (p.adoption_score as number) > 90) && (
                <text
                  x={cx + (cx > W - 120 ? -10 : 10)}
                  y={cy + 4}
                  textAnchor={cx > W - 120 ? 'end' : 'start'}
                  fontSize="11.5"
                  fontWeight={isSelected ? '700' : '500'}
                  fill="hsl(216, 26%, 14%)"
                  style={{ pointerEvents: 'none' }}
                >
                  {p.display_name}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}
