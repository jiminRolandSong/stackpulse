import { useCallback, useEffect, useMemo, useState } from 'react';
import { getCompare, getPipelineStatus, getProjects, getProjectTimeseries } from './api';
import { CatalogTable } from './components/CatalogTable';
import { CompareView } from './components/CompareView';
import { ProjectInspector } from './components/ProjectInspector';
import { QuadrantChart } from './components/QuadrantChart';
import { StatusView } from './components/StatusView';
import type {
  ComparePayload,
  PipelineStatusPayload,
  ProjectPoint,
  ProjectTimeseriesPayload,
  RangeKey,
} from './types';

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
] as const;

const VALID_RANGES = new Set<RangeKey>(['7d', '30d', '90d']);
const VALID_CATEGORIES = new Set<string>(CATEGORIES.map((c) => c.key));

const PRESET_PAIRS = [
  ['duckdb', 'clickhouse', 'duckdb vs clickhouse'],
  ['apache-iceberg', 'delta-lake', 'iceberg vs delta-lake'],
  ['apache-kafka', 'redpanda', 'kafka vs redpanda'],
  ['dbt-core', 'sqlmesh', 'dbt-core vs sqlmesh'],
  ['vllm', 'qdrant', 'vllm vs qdrant'],
] as const;

function parseUrlState() {
  const path = window.location.pathname.replace(/\/+$/, '');
  const params = new URLSearchParams(window.location.search);

  let tab: Tab = 'radar';
  const tabParam = params.get('tab');
  if (tabParam === 'compare' || tabParam === 'status' || tabParam === 'radar') {
    tab = tabParam;
  } else if (path === '/status') {
    tab = 'status';
  } else if (path === '/compare') {
    tab = 'compare';
  }

  const rawRange = params.get('range') as RangeKey | null;
  const range: RangeKey = rawRange && VALID_RANGES.has(rawRange) ? rawRange : '30d';

  const rawCat = params.get('category');
  const category = rawCat && VALID_CATEGORIES.has(rawCat) ? rawCat : 'all';

  const selectedId = params.get('project') || 'duckdb';
  const leftId = params.get('a') || 'duckdb';
  const rightId = params.get('b') && params.get('b') !== leftId ? (params.get('b') as string) : leftId === 'clickhouse' ? 'duckdb' : 'clickhouse';

  return { tab, range, category, selectedId, leftId, rightId };
}

function BrandMark() {
  return (
    <svg className="brand-icon" viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <rect x="1" y="1" width="30" height="30" rx="8" fill="#F8F6F2" stroke="#D8D2C6" strokeWidth="1.5" />
      <rect x="16" y="6" width="10" height="10" rx="1.5" fill="#E3F2EC" />
      <line x1="6" y1="16" x2="26" y2="16" stroke="#C5BEB0" strokeWidth="1.2" strokeDasharray="2 2" />
      <line x1="16" y1="6" x2="16" y2="26" stroke="#C5BEB0" strokeWidth="1.2" strokeDasharray="2 2" />
      <circle cx="21" cy="11" r="5" stroke="#0C6E91" strokeWidth="1.2" strokeOpacity="0.35" />
      <circle cx="21" cy="11" r="2.8" fill="#0C6E91" stroke="#FFFFFF" strokeWidth="1" />
      <circle cx="11" cy="10.5" r="2.2" fill="#D94F26" stroke="#FFFFFF" strokeWidth="1" />
      <circle cx="22" cy="21.5" r="1.9" fill="#1E7B5A" stroke="#FFFFFF" strokeWidth="1" />
    </svg>
  );
}

export function App() {
  const initial = useMemo(() => parseUrlState(), []);

  const [tab, setTab] = useState<Tab>(initial.tab);
  const [category, setCategory] = useState<string>(initial.category);
  const [range, setRange] = useState<RangeKey>(initial.range);

  const [projects, setProjects] = useState<ProjectPoint[]>([]);
  const [allProjects, setAllProjects] = useState<ProjectPoint[]>([]);
  const [selectedId, setSelectedId] = useState<string>(initial.selectedId);
  const [inspectorTs, setInspectorTs] = useState<ProjectTimeseriesPayload | null>(null);
  const [isLive, setIsLive] = useState<boolean>(false);

  const [leftId, setLeftId] = useState<string>(initial.leftId);
  const [rightId, setRightId] = useState<string>(initial.rightId);
  const [compareData, setCompareData] = useState<ComparePayload | null>(null);

  const [statusData, setStatusData] = useState<PipelineStatusPayload | null>(null);
  const [statusLoading, setStatusLoading] = useState<boolean>(false);

  // Sync URL query parameters without pushing noisy history entries
  useEffect(() => {
    const params = new URLSearchParams();
    params.set('tab', tab);
    if (tab !== 'status') {
      params.set('range', range);
    }
    if (tab === 'radar') {
      if (category !== 'all') params.set('category', category);
      if (selectedId) params.set('project', selectedId);
    } else if (tab === 'compare') {
      params.set('a', leftId);
      params.set('b', rightId);
    }
    const nextSearch = `?${params.toString()}`;
    if (window.location.search !== nextSearch) {
      window.history.replaceState(null, '', `${window.location.pathname}${nextSearch}`);
    }
  }, [tab, category, range, selectedId, leftId, rightId]);

  useEffect(() => {
    const onPopState = () => {
      const next = parseUrlState();
      setTab(next.tab);
      setCategory(next.category);
      setRange(next.range);
      setSelectedId(next.selectedId);
      setLeftId(next.leftId);
      setRightId(next.rightId);
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  // Fetch filtered projects list for radar/catalog
  useEffect(() => {
    let active = true;
    getProjects(range, category).then((res) => {
      if (!active) return;
      setProjects(res.data);
      setIsLive(res.live);
      if (category === 'all') setAllProjects(res.data);
      if (res.data.length > 0) {
        setSelectedId((prev) =>
          res.data.some((p) => p.project_id === prev) ? prev : res.data[0].project_id
        );
      }
    });
    return () => {
      active = false;
    };
  }, [range, category]);

  // Keep full 36-project catalog fresh for peer selectors & Compare dropdowns
  useEffect(() => {
    if (category === 'all') return;
    let active = true;
    getProjects(range, 'all').then((res) => {
      if (active) setAllProjects(res.data);
    });
    return () => {
      active = false;
    };
  }, [range, category]);

  // Fetch inspector timeseries on radar tab
  useEffect(() => {
    if (tab !== 'radar' || !selectedId) return;
    let active = true;
    getProjectTimeseries(selectedId, range).then((res) => {
      if (!active) return;
      setInspectorTs(res.data);
      setIsLive(res.live);
    });
    return () => {
      active = false;
    };
  }, [tab, selectedId, range]);

  // Fetch comparison data on compare tab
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

  const loadStatus = useCallback(() => {
    setStatusLoading(true);
    getPipelineStatus()
      .then((res) => {
        setStatusData(res.data);
        setIsLive(res.live);
      })
      .finally(() => {
        setStatusLoading(false);
      });
  }, []);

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
    if (a === b) return;
    setLeftId(a);
    setRightId(b);
    setTab('compare');
  };

  const handleToggleCategory = (cat: string) => {
    setCategory((prev) => (prev === cat ? 'all' : cat));
  };

  const handleCompareWithSelected = (targetId: string) => {
    const base = selectedProject?.project_id ?? 'duckdb';
    if (base !== targetId) {
      openCompare(base, targetId);
    }
  };

  const handleSwapCompare = () => {
    setLeftId(rightId);
    setRightId(leftId);
  };

  const fullCatalog = allProjects.length > 0 ? allProjects : projects;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-left">
          <button id="brand-home" type="button" className="brand" onClick={() => setTab('radar')}>
            <BrandMark />
            <span className="brand-text">
              <span className="brand-mark">StackPulse</span>
              <span className="brand-tag">Data &amp; AI Infra Radar</span>
            </span>
          </button>
        </div>

        <div className="topbar-right">
          <nav className="nav-tabs" aria-label="Primary navigation">
            <button
              id="nav-radar"
              type="button"
              className="nav-tab"
              aria-current={tab === 'radar' ? 'page' : undefined}
              onClick={() => setTab('radar')}
            >
              Quadrant Radar
            </button>
            <button
              id="nav-compare"
              type="button"
              className="nav-tab"
              aria-current={tab === 'compare' ? 'page' : undefined}
              onClick={() => setTab('compare')}
            >
              1:1 Compare
            </button>
            <button
              id="nav-status"
              type="button"
              className="nav-tab"
              aria-current={tab === 'status' ? 'page' : undefined}
              onClick={() => setTab('status')}
            >
              /status SLO
            </button>
          </nav>

          <span
            className={`mode-pill ${isLive ? 'mode-pill-live' : 'mode-pill-preview'}`}
            title={
              isLive
                ? 'Connected to live read-only FastAPI backend'
                : 'Offline preview dataset mirroring the v0.1 FastAPI contract'
            }
          >
            {isLive ? 'LIVE API' : `PREVIEW (${fullCatalog.length || 36} seeds)`}
          </span>
        </div>
      </header>

      {!isLive && (
        <div className="preview-bar" role="status">
          Preview data active because <code>VITE_API_BASE_URL</code> is not connected. Showing all 36 catalog seeds matching the v0.1 API contract, including abstentions and DQ flags.
        </div>
      )}

      <main>
        {tab === 'radar' && (
          <>
            <section className="page-header">
              <div>
                <h1>Hype vs. Adoption Radar</h1>
                <p className="page-subtitle">
                  Social mentions (Bluesky, Hacker News) plotted against package downloads, Docker pulls, and GitHub contributors. Trust and DQ audits stay separate.
                </p>
              </div>
              <div className="filter-pills" role="group" aria-label="Time window">
                {(['7d', '30d', '90d'] as RangeKey[]).map((r) => (
                  <button
                    key={r}
                    id={`range-${r}`}
                    type="button"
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
                    type="button"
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
                  type="button"
                  className="preset-link"
                  onClick={() => openCompare(a, b)}
                >
                  {label}
                </button>
              ))}
            </div>

            <section className="main-grid">
              <QuadrantChart
                projects={projects}
                selectedId={selectedProject?.project_id ?? null}
                activeCategory={category}
                onSelect={(p) => setSelectedId(p.project_id)}
                onToggleCategory={handleToggleCategory}
              />

              {selectedProject && (
                <ProjectInspector
                  project={selectedProject}
                  allProjects={fullCatalog}
                  range={range}
                  timeseries={inspectorTs}
                  onCompare={openCompare}
                />
              )}
            </section>

            <CatalogTable
              projects={projects}
              selectedId={selectedProject?.project_id ?? null}
              onSelect={(p) => setSelectedId(p.project_id)}
              onCompareWithSelected={handleCompareWithSelected}
            />
          </>
        )}

        {tab === 'compare' && (
          <CompareView
            allProjects={fullCatalog}
            leftId={leftId}
            rightId={rightId}
            range={range}
            payload={compareData}
            presetPairs={PRESET_PAIRS}
            onChangeLeft={setLeftId}
            onChangeRight={setRightId}
            onSwap={handleSwapCompare}
            onSelectPair={openCompare}
            onChangeRange={setRange}
          />
        )}

        {tab === 'status' && (
          <StatusView
            status={statusData}
            isLive={isLive}
            loading={statusLoading}
            onRefresh={loadStatus}
          />
        )}
      </main>

      <footer className="site-footer">
        <span>StackPulse v0.1 (Serverless-First ADR-001)</span>
        <span className="mono">90d mention TTL | Permanent daily aggregates | No silent backfill</span>
      </footer>
    </div>
  );
}

export default App;
