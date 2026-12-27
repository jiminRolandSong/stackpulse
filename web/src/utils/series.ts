import type { GithubMetricKey, GithubPoint, PackagePoint, SocialPoint } from '../types';

const SHORT_MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'] as const;

export const CATEGORY_COLOR: Record<string, string> = {
  olap: 'hsl(196, 84%, 28%)',
  lakehouse: 'hsl(158, 62%, 30%)',
  streaming: 'hsl(14, 76%, 48%)',
  db: 'hsl(220, 62%, 38%)',
  orchestration: 'hsl(35, 84%, 38%)',
  'ai-infra': 'hsl(344, 62%, 44%)',
  observability: 'hsl(204, 28%, 42%)',
};

export const CATEGORY_LABEL: Record<string, string> = {
  olap: 'OLAP',
  lakehouse: 'Lakehouse',
  streaming: 'Streaming',
  db: 'Databases',
  orchestration: 'Orchestration',
  'ai-infra': 'AI Infra',
  observability: 'Observability',
};

export function toSafeNumber(v: number | string | null | undefined): number | null {
  if (v === null || v === undefined || v === '') return null;
  const num = typeof v === 'number' ? v : Number(v);
  return Number.isFinite(num) ? num : null;
}

export function formatCompactNumber(n: number): string {
  const abs = Math.abs(n);
  if (abs >= 1_000_000_000) return `${(n / 1_000_000_000).toFixed(1)}B`;
  if (abs >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (abs >= 10_000) return `${(n / 1_000).toFixed(0)}k`;
  if (abs >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
  return `${Math.round(n)}`;
}

export function formatShortDate(isoDate: string): string {
  const parts = isoDate.slice(0, 10).split('-');
  if (parts.length !== 3) return isoDate;
  const monthIdx = Number(parts[1]) - 1;
  const day = Number(parts[2]);
  if (!Number.isFinite(monthIdx) || !Number.isFinite(day) || monthIdx < 0 || monthIdx > 11) {
    return isoDate;
  }
  return `${SHORT_MONTHS[monthIdx]} ${day}`;
}

export function formatUtcStamp(iso: string | null): string {
  if (!iso) return '—';
  const cleaned = iso.slice(0, 19).replace('T', ' ');
  return `${cleaned} UTC`;
}

export function aggregateGithubByDate(
  rows: GithubPoint[],
  metric: GithubMetricKey
): Map<string, number> {
  const map = new Map<string, number>();
  for (const row of rows) {
    const val = toSafeNumber(row[metric]);
    if (val === null) continue;
    const key = row.date_day.slice(0, 10);
    map.set(key, (map.get(key) ?? 0) + val);
  }
  return map;
}

export function aggregatePackagesByDate(rows: PackagePoint[]): {
  byDate: Map<string, number>;
  registries: string[];
} {
  const byDate = new Map<string, number>();
  const regSet = new Set<string>();

  for (const row of rows) {
    if (row.registry) regSet.add(row.registry);
    const daily = toSafeNumber(row.downloads_daily);
    if (daily === null) continue;
    const key = row.date_day.slice(0, 10);
    byDate.set(key, (byDate.get(key) ?? 0) + daily);
  }

  return {
    byDate,
    registries: Array.from(regSet).sort(),
  };
}

export function aggregateSocialByDate(rows: SocialPoint[]): {
  totalByDate: Map<string, number>;
  blueskyByDate: Map<string, number>;
  hnByDate: Map<string, number>;
} {
  const totalByDate = new Map<string, number>();
  const blueskyByDate = new Map<string, number>();
  const hnByDate = new Map<string, number>();

  for (const row of rows) {
    const key = row.date_day.slice(0, 10);
    const val = toSafeNumber(row.mentions) ?? 0;
    totalByDate.set(key, (totalByDate.get(key) ?? 0) + val);

    const src = row.source.toLowerCase();
    if (src === 'bluesky') {
      blueskyByDate.set(key, (blueskyByDate.get(key) ?? 0) + val);
    } else if (src === 'hackernews' || src === 'hn') {
      hnByDate.set(key, (hnByDate.get(key) ?? 0) + val);
    }
  }

  return { totalByDate, blueskyByDate, hnByDate };
}

export function alignDualSeries(
  leftMap: Map<string, number>,
  rightMap: Map<string, number>
): {
  dates: string[];
  left: Array<number | null>;
  right: Array<number | null>;
} {
  const dateSet = new Set<string>();
  for (const d of leftMap.keys()) dateSet.add(d);
  for (const d of rightMap.keys()) dateSet.add(d);

  const dates = Array.from(dateSet).sort();
  return {
    dates,
    left: dates.map((d) => (leftMap.has(d) ? (leftMap.get(d) ?? null) : null)),
    right: dates.map((d) => (rightMap.has(d) ? (rightMap.get(d) ?? null) : null)),
  };
}

export function seriesToOrderedArray(
  map: Map<string, number>
): Array<{ date: string; value: number }> {
  return Array.from(map.keys())
    .sort()
    .map((date) => ({ date, value: map.get(date) ?? 0 }));
}
