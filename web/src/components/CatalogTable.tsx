import { useMemo, useState } from 'react';
import type { DqStatus, ProjectPoint, QuadrantKey } from '../types';
import { CATEGORY_COLOR } from '../utils/series';

interface CatalogTableProps {
  projects: ProjectPoint[];
  selectedId: string | null;
  onSelect: (project: ProjectPoint) => void;
  onCompareWithSelected: (projectId: string) => void;
}

type SortKey =
  | 'display_name'
  | 'hype_score'
  | 'adoption_score'
  | 'scorecard_score'
  | 'open_advisories'
  | 'dq_status';

type QuadrantFilter = 'all' | QuadrantKey;

const DQ_RANK: Record<DqStatus, number> = {
  ok: 0,
  inconclusive: 1,
  warn: 2,
  degraded: 3,
};

const QUADRANT_OPTIONS: Array<{ key: QuadrantFilter; label: string }> = [
  { key: 'all', label: 'All' },
  { key: 'breakout', label: 'Breakout' },
  { key: 'hype_heavy', label: 'Hype-Heavy' },
  { key: 'quiet_workhorse', label: 'Quiet Workhorse' },
  { key: 'emerging', label: 'Emerging' },
  { key: 'insufficient_data', label: 'Abstained' },
];

const QUADRANT_SHORT: Record<QuadrantKey, string> = {
  breakout: 'Breakout',
  hype_heavy: 'Hype-Heavy',
  quiet_workhorse: 'Quiet Workhorse',
  emerging: 'Emerging',
  insufficient_data: 'Abstained',
};

export function CatalogTable({
  projects,
  selectedId,
  onSelect,
  onCompareWithSelected,
}: CatalogTableProps) {
  const [query, setQuery] = useState('');
  const [quadrantFilter, setQuadrantFilter] = useState<QuadrantFilter>('all');
  const [sortKey, setSortKey] = useState<SortKey>('adoption_score');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');

  const counts = useMemo(() => {
    const map: Record<QuadrantFilter, number> = {
      all: projects.length,
      breakout: 0,
      hype_heavy: 0,
      quiet_workhorse: 0,
      emerging: 0,
      insufficient_data: 0,
    };
    for (const p of projects) {
      map[p.quadrant] = (map[p.quadrant] ?? 0) + 1;
    }
    return map;
  }, [projects]);

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortKey(key);
      setSortDir(key === 'display_name' || key === 'open_advisories' || key === 'dq_status' ? 'asc' : 'desc');
    }
  };

  const filteredAndSorted = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const filtered = projects.filter((p) => {
      if (quadrantFilter !== 'all' && p.quadrant !== quadrantFilter) return false;
      if (!needle) return true;
      return (
        p.display_name.toLowerCase().includes(needle) ||
        p.project_id.toLowerCase().includes(needle) ||
        p.category.toLowerCase().includes(needle)
      );
    });

    const mult = sortDir === 'asc' ? 1 : -1;
    return [...filtered].sort((a, b) => {
      if (sortKey === 'display_name') {
        return a.display_name.localeCompare(b.display_name) * mult;
      }
      if (sortKey === 'dq_status') {
        return (DQ_RANK[a.dq_status] - DQ_RANK[b.dq_status]) * mult || a.display_name.localeCompare(b.display_name);
      }
      const va = a[sortKey];
      const vb = b[sortKey];
      if (va === null && vb === null) return a.display_name.localeCompare(b.display_name);
      if (va === null) return 1; // Always push nulls last
      if (vb === null) return -1;
      return (va - vb) * mult || a.display_name.localeCompare(b.display_name);
    });
  }, [projects, query, quadrantFilter, sortKey, sortDir]);

  const sortIndicator = (key: SortKey) => {
    if (sortKey !== key) return null;
    return <span className="sort-arrow" aria-hidden="true">{sortDir === 'asc' ? '▲' : '▼'}</span>;
  };

  const ariaSort = (key: SortKey): 'ascending' | 'descending' | 'none' =>
    sortKey === key ? (sortDir === 'asc' ? 'ascending' : 'descending') : 'none';

  return (
    <section className="panel table-panel" aria-label="Tracked projects catalog table">
      <div className="panel-header">
        <div>
          <h2 className="panel-title">Tracked Seed Catalog</h2>
        </div>
        <span className="panel-meta">
          Showing <strong className="mono">{filteredAndSorted.length}</strong> of{' '}
          <strong className="mono">{projects.length}</strong> projects · click any row to inspect
        </span>
      </div>

      <div className="table-toolbar">
        <div className="filter-pills" role="group" aria-label="Quadrant filter">
          {QUADRANT_OPTIONS.map((opt) => (
            <button
              key={opt.key}
              id={`quad-filter-${opt.key}`}
              type="button"
              className="pill-btn pill-btn-sm"
              data-active={quadrantFilter === opt.key}
              onClick={() => setQuadrantFilter(opt.key)}
            >
              {opt.label}
              <span className="pill-count">{counts[opt.key]}</span>
            </button>
          ))}
        </div>

        <label htmlFor="catalog-search" className="sr-only">
          Filter projects by name, slug, or category
        </label>
        <input
          id="catalog-search"
          type="search"
          className="search-input"
          placeholder="Filter by name, slug, or category..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>

      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr className="group-row">
              <th scope="colgroup">Entity</th>
              <th scope="colgroup" colSpan={3}>Momentum Percentiles</th>
              <th scope="colgroup" colSpan={3} className="group-trust">
                Independent Trust &amp; DQ (Separated)
              </th>
              <th scope="colgroup">Action</th>
            </tr>
            <tr>
              <th aria-sort={ariaSort('display_name')}>
                <button type="button" className="sort-btn" onClick={() => toggleSort('display_name')}>
                  Project {sortIndicator('display_name')}
                </button>
              </th>
              <th aria-sort={ariaSort('hype_score')}>
                <button type="button" className="sort-btn" onClick={() => toggleSort('hype_score')}>
                  Hype {sortIndicator('hype_score')}
                </button>
              </th>
              <th aria-sort={ariaSort('adoption_score')}>
                <button type="button" className="sort-btn" onClick={() => toggleSort('adoption_score')}>
                  Adoption {sortIndicator('adoption_score')}
                </button>
              </th>
              <th>Quadrant</th>
              <th className="col-trust" aria-sort={ariaSort('scorecard_score')}>
                <button type="button" className="sort-btn" onClick={() => toggleSort('scorecard_score')}>
                  Scorecard {sortIndicator('scorecard_score')}
                </button>
              </th>
              <th className="col-trust" aria-sort={ariaSort('open_advisories')}>
                <button type="button" className="sort-btn" onClick={() => toggleSort('open_advisories')}>
                  Advisories {sortIndicator('open_advisories')}
                </button>
              </th>
              <th className="col-trust" aria-sort={ariaSort('dq_status')}>
                <button type="button" className="sort-btn" onClick={() => toggleSort('dq_status')}>
                  GH Archive DQ {sortIndicator('dq_status')}
                </button>
              </th>
              <th>Compare</th>
            </tr>
          </thead>
          <tbody>
            {filteredAndSorted.length === 0 ? (
              <tr>
                <td colSpan={8} className="empty-row-msg">
                  No projects match the current filter. Try clearing the search or switching quadrant.
                </td>
              </tr>
            ) : (
              filteredAndSorted.map((p) => {
                const isSelected = p.project_id === selectedId;
                return (
                  <tr
                    key={p.project_id}
                    data-selected={isSelected}
                    onClick={() => onSelect(p)}
                  >
                    <td>
                      <div className="project-cell">
                        <span className="project-cell-name">
                          <span
                            className="legend-swatch"
                            style={{ backgroundColor: CATEGORY_COLOR[p.category] ?? 'var(--accent-primary)' }}
                          />
                          {p.display_name}
                        </span>
                        <span className="project-cell-cat">{p.category}</span>
                      </div>
                    </td>
                    <td>
                      {p.hype_score !== null ? (
                        <div className="score-cell">
                          <span className="mono" style={{ width: 34 }}>{p.hype_score.toFixed(1)}</span>
                          <span className="cell-bar" aria-hidden="true">
                            <span className="cell-bar-fill" style={{ width: `${p.hype_score}%` }} />
                          </span>
                        </div>
                      ) : (
                        <span className="mono" style={{ color: 'var(--ink-muted)' }}>—</span>
                      )}
                    </td>
                    <td>
                      {p.adoption_score !== null ? (
                        <div className="score-cell">
                          <span className="mono" style={{ width: 34 }}>{p.adoption_score.toFixed(1)}</span>
                          <span className="cell-bar" aria-hidden="true">
                            <span className="cell-bar-fill cell-bar-adopt" style={{ width: `${p.adoption_score}%` }} />
                          </span>
                        </div>
                      ) : (
                        <span className="mono" style={{ color: 'var(--ink-muted)' }}>—</span>
                      )}
                    </td>
                    <td>
                      <span className={`quadrant-pill quadrant-${p.quadrant}`}>
                        {QUADRANT_SHORT[p.quadrant]}
                      </span>
                    </td>
                    <td className="col-trust mono">
                      {p.scorecard_score !== null ? p.scorecard_score.toFixed(1) : '—'}
                    </td>
                    <td className="col-trust mono">
                      {p.open_advisories !== null ? p.open_advisories : '—'}
                    </td>
                    <td className="col-trust">
                      <span className={`badge badge-${p.dq_status}`}>{p.dq_status}</span>
                    </td>
                    <td>
                      <button
                        type="button"
                        className="vs-btn"
                        disabled={isSelected}
                        title={isSelected ? 'Currently selected' : `Compare with ${p.display_name}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onCompareWithSelected(p.project_id);
                        }}
                      >
                        vs
                      </button>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
