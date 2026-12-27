import { useEffect, useMemo, useState } from 'react';
import { getCompare, getPipelineStatus, getProjects } from './api';
import { CompareView } from './components/CompareView';
import { QuadrantChart } from './components/QuadrantChart';
import { StatusView } from './components/StatusView';
import type { ComparePayload, PipelineStatusPayload, ProjectPoint, RangeKey } from './types';

type Tab = 'radar' | 'compare' | 'status';

const CATEGORIES = [
  { key: 'all', label: 'All Stacks' },
  { key: 'olap', label: 'OLAP' },
  { key: 'lakehouse', label: 'Lakehouse' },
  { key: 'streaming', label: 'Streaming' },
  { key: 'db', label: 'Databases' },
  { key: 'orchestration', label: 'Orchestration' },
  { key: 'ai-infra', label: 'AI Infra' },
  { key: 'observability', label: 'Observability' },
];

const PRESET_PAIRS: Array<[string, string, string]> = [
  ['duckdb', 'clickhouse', 'duckdb vs clickhouse'],
  ['apache-iceberg', 'delta-lake', 'iceberg vs delta-lake'],
  ['apache-kafka', 'redpanda', 'kafka vs redpanda'],
  ['dbt-core', 'sqlmesh', 'dbt-core vs sqlmesh'],
];

const QUADRANT_LABELS: Record<ProjectPoint['quadrant'], string> = {
  breakout: 'Breakout (High Hype + High Adoption)',
  hype_heavy: 'Hype-Heavy (Social Buzz Ahead of Adoption)',
  quiet_workhorse: 'Quiet Workhorse (Strong Adoption, Low Noise)',
  emerging: 'Emerging',
  insufficient_data: 'Insufficient Data (Abstained)',
};

export function App() {
  const [tab, setTab] = useState<Tab>('radar');
  const [category, setCategory] = useState<string>('all');
  const [range, setRange] = useState<RangeKey>('30d');

  const [projects, setProjects] = useState<ProjectPoint[]>([]);
  const [allProjects, setAllProjects] = useState<ProjectPoint[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>('duckdb');
  const [isLive, setIsLive] = useState<boolean>(false);

  const [leftId, setLeftId] = useState<string>('duckdb');
  const [rightId, setRightId] = useState<string>('clickhouse');
  const [compareData, setCompareData] = useState<ComparePayload | null>(null);
  const [statusData, setStatusData] = useState<PipelineStatusPayload | null>(null);

  useEffect(() => {
    let active = true;
    getProjects(range, category).then((res) => {
      if (!active) return;
      setProjects(res.data);
      setIsLive(res.live);
      if (category === 'all') setAllProjects(res.data);
      if (res.data.length > 0 && !res.data.some((p) => p.project_id === selectedId)) {
        setSelectedId(res.data[0].project_id);
      }
    });
    return () => {
      active = false;
    };
  }, [range, category]);

  useEffect(() => {
    let active = true;
    if (allProjects.length === 0) {
      getProjects(range, 'all').then((res) => {
        if (active) setAllProjects(res.data);
      });
    }
    return () => {
      active = false;
    };
  }, [range, allProjects.length]);

  useEffect(() => {
    if (tab !== 'compare') return;
    let active = true;
    getCompare(leftId, rightId, range).then((res) => {
      if (!active) return;
      setCompareData(res.data);
      setIsLive(res.live);
    });
    return () => {
      active = false;
    };
  }, [tab, leftId, rightId, range]);

  useEffect(() => {
    if (tab !== 'status') return;
    let active = true;
    getPipelineStatus().then((res) => {
      if (!active) return;
      setStatusData(res.data);
      setIsLive(res.live);
    });
    return () => {
      active = false;
    };
  }, [tab]);

  const selectedProject = useMemo(
    () => projects.find((p) => p.project_id === selectedId) ?? projects[0] ?? null,
    [projects, selectedId]
  );

  const openCompare = (a: string, b: string) => {
    setLeftId(a);
    setRightId(b);
    setTab('compare');
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <button id="brand-home" className="brand" onClick={() => setTab('radar')}>
          <span className="brand-mark">StackPulse</span>
          <span className="brand-tag">Data &amp; AI Infra Radar</span>
        </button>

        <nav className="nav-tabs" aria-label="Primary navigation">
          <button
            id="nav-radar"
            className="nav-tab"
            aria-current={tab === 'radar' ? 'page' : undefined}
            onClick={() => setTab('radar')}
          >
            Quadrant Radar
          </button>
          <button
            id="nav-compare"
            className="nav-tab"
            aria-current={tab === 'compare' ? 'page' : undefined}
            onClick={() => setTab('compare')}
          >
            1:1 Compare
          </button>
          <button
            id="nav-status"
            className="nav-tab"
            aria-current={tab === 'status' ? 'page' : undefined}
            onClick={() => setTab('status')}
          >
            /status SLO
          </button>
        </nav>
      </header>

      <div className="data-source-banner" role="status">
        <span>
          {isLive
            ? 'Connected to live StackPulse FastAPI backend (read-only PostgreSQL + cached edge responses).'
            : 'Preview dataset active (FastAPI backend not detected at VITE_API_BASE_URL). All charts reflect the exact v0.1 API contract.'}
        </span>
        <span className={`badge ${isLive ? 'badge-ok' : 'badge-inconclusive'}`}>
          {isLive ? 'LIVE API' : 'PREVIEW MODE'}
        </span>
      </div>

      <main>
        {tab === 'radar' && (
          <>
            <section className="page-header">
              <div>
                <h1>Hype vs. Real Adoption Across Data &amp; AI Infrastructure</h1>
                <p className="page-subtitle">
                  Separating social buzz (Bluesky + Hacker News) from actual engineering adoption (PyPI, npm, Crates.io, Docker Hub pulls, and GH Archive contributors) with independent security &amp; data-quality audits.
                </p>
              </div>
              <div className="filter-pills">
                {(['7d', '30d', '90d'] as RangeKey[]).map((r) => (
                  <button
                    key={r}
                    id={`range-${r}`}
                    className="pill-btn mono"
                    data-active={range === r}
                    onClick={() => setRange(r)}
                  >
                    {r}
                  </button>
                ))}
              </div>
            </section>

            <div className="control-strip">
              <div className="filter-pills" role="group" aria-label="Category filter">
                {CATEGORIES.map((c) => (
                  <button
                    key={c.key}
                    id={`cat-${c.key}`}
                    className="pill-btn"
                    data-active={category === c.key}
                    onClick={() => setCategory(c.key)}
                  >
                    {c.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="preset-bar">
              <span>Quick comparisons:</span>
              {PRESET_PAIRS.map(([a, b, label]) => (
                <button
                  key={label}
                  className="preset-link"
                  onClick={() => openCompare(a, b)}
                >
                  {label}
                </button>
              ))}
            </div>

            <section className="main-grid">
              <div className="panel">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 10 }}>
                  <h2 style={{ fontSize: 17 }}>Hype × Adoption Quadrant</h2>
                  <span className="mono" style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
                    {projects.length} tracked · {range} window
                  </span>
                </div>
                <QuadrantChart
                  projects={projects}
                  selectedId={selectedProject?.project_id ?? null}
                  onSelect={(p) => setSelectedId(p.project_id)}
                />
              </div>

              {selectedProject && (
                <aside className="panel" aria-label="Selected project details">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 10 }}>
                    <div>
                      <div className="mono" style={{ fontSize: 11.5, color: 'var(--ink-muted)', textTransform: 'uppercase' }}>
                        {selectedProject.category}
                      </div>
                      <h2 style={{ fontSize: 21, marginTop: 2 }}>{selectedProject.display_name}</h2>
                    </div>
                    <span className={`badge badge-${selectedProject.dq_status}`}>
                      DQ: {selectedProject.dq_status}
                    </span>
                  </div>

                  <p style={{ margin: '8px 0 0', fontSize: 12.5, color: 'var(--ink-secondary)' }}>
                    {QUADRANT_LABELS[selectedProject.quadrant]}
                  </p>

                  <div className="inspector-meta">
                    <div className="metric-box">
                      <div className="metric-label">Hype Percentile</div>
                      <div className="metric-val">
                        {selectedProject.hype_score !== null ? selectedProject.hype_score.toFixed(1) : '—'}
                      </div>
                    </div>
                    <div className="metric-box">
                      <div className="metric-label">Adoption Percentile</div>
                      <div className="metric-val">
                        {selectedProject.adoption_score !== null ? selectedProject.adoption_score.toFixed(1) : '—'}
                      </div>
                    </div>
                  </div>

                  <div className="trust-row">
                    <div style={{ fontSize: 11.5, fontWeight: 600, color: 'var(--ink-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                      Independent Trust Signals
                    </div>
                    <div className="trust-item">
                      <span>OpenSSF Scorecard</span>
                      <span className="mono" style={{ fontWeight: 600 }}>
                        {selectedProject.scorecard_score !== null ? `${selectedProject.scorecard_score.toFixed(1)} / 10` : 'Unmeasured'}
                      </span>
                    </div>
                    <div className="trust-item">
                      <span>Open Advisories (deps.dev)</span>
                      <span className="mono" style={{ fontWeight: 600 }}>
                        {selectedProject.open_advisories !== null ? selectedProject.open_advisories : 'Unmeasured'}
                      </span>
                    </div>
                    <div className="trust-item">
                      <span>GH Archive Audit</span>
                      <span className={`badge badge-${selectedProject.dq_status}`}>{selectedProject.dq_status}</span>
                    </div>
                  </div>

                  <button
                    id="inspect-compare-btn"
                    className="primary-action"
                    onClick={() => {
                      const peer =
                        allProjects.find(
                          (p) => p.category === selectedProject.category && p.project_id !== selectedProject.project_id
                        ) ?? allProjects.find((p) => p.project_id !== selectedProject.project_id);
                      if (peer) openCompare(selectedProject.project_id, peer.project_id);
                    }}
                  >
                    Compare {selectedProject.display_name} Head-to-Head →
                  </button>
                </aside>
              )}
            </section>

            <section className="panel table-panel" aria-label="Tracked projects table">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
                <h2 style={{ fontSize: 17 }}>Tracked Seed Catalog</h2>
                <span style={{ fontSize: 12.5, color: 'var(--ink-muted)' }}>Click any row to inspect or compare</span>
              </div>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Project</th>
                    <th>Category</th>
                    <th>Hype</th>
                    <th>Adoption</th>
                    <th>Scorecard</th>
                    <th>Advisories</th>
                    <th>GH Archive DQ</th>
                  </tr>
                </thead>
                <tbody>
                  {projects.map((p) => (
                    <tr
                      key={p.project_id}
                      data-selected={p.project_id === selectedProject?.project_id}
                      onClick={() => setSelectedId(p.project_id)}
                    >
                      <td style={{ fontWeight: 600 }}>{p.display_name}</td>
                      <td className="mono" style={{ color: 'var(--ink-secondary)' }}>{p.category}</td>
                      <td className="mono">{p.hype_score !== null ? p.hype_score.toFixed(1) : '—'}</td>
                      <td className="mono">{p.adoption_score !== null ? p.adoption_score.toFixed(1) : '—'}</td>
                      <td className="mono">{p.scorecard_score !== null ? p.scorecard_score.toFixed(1) : '—'}</td>
                      <td className="mono">{p.open_advisories !== null ? p.open_advisories : '—'}</td>
                      <td>
                        <span className={`badge badge-${p.dq_status}`}>{p.dq_status}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          </>
        )}

        {tab === 'compare' && (
          <CompareView
            allProjects={allProjects.length > 0 ? allProjects : projects}
            leftId={leftId}
            rightId={rightId}
            range={range}
            payload={compareData}
            onChangeLeft={setLeftId}
            onChangeRight={setRightId}
            onChangeRange={setRange}
          />
        )}

        {tab === 'status' && <StatusView status={statusData} />}
      </main>

      <footer className="site-footer">
        <span>StackPulse v0.1 · Decoupled Serverless-First Architecture (ADR-001)</span>
        <span className="mono">90d mention TTL · Permanent daily aggregates · No silent backfill</span>
      </footer>
    </div>
  );
}

export default App;
