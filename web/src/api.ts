import {
  buildPreviewCompare,
  buildPreviewStatus,
  buildPreviewTimeseries,
  getPreviewProjects,
} from './sampleData';
import type {
  ComparePayload,
  PipelineStatusPayload,
  ProjectPoint,
  ProjectTimeseriesPayload,
  RangeKey,
} from './types';

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '');

export interface FetchResult<T> {
  data: T;
  live: boolean;
}

async function fetchJson<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { headers: { Accept: 'application/json' } });
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

export async function getProjects(range: RangeKey, category?: string): Promise<FetchResult<ProjectPoint[]>> {
  const qs = new URLSearchParams({ range });
  if (category && category !== 'all') qs.set('category', category);
  try {
    const payload = await fetchJson<{ projects: ProjectPoint[] }>(`/api/v1/projects?${qs.toString()}`);
    if (payload.projects.length > 0) {
      return { data: payload.projects, live: true };
    }
  } catch {
    // Fallback to preview mode cleanly when API is not running locally
  }
  return { data: getPreviewProjects(range, category), live: false };
}

export async function getProjectTimeseries(
  projectId: string,
  range: RangeKey
): Promise<FetchResult<ProjectTimeseriesPayload>> {
  const qs = new URLSearchParams({ range });
  try {
    const payload = await fetchJson<ProjectTimeseriesPayload>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/timeseries?${qs.toString()}`
    );
    return { data: payload, live: true };
  } catch {
    return { data: buildPreviewTimeseries(projectId, range), live: false };
  }
}

export async function getCompare(a: string, b: string, range: RangeKey): Promise<FetchResult<ComparePayload>> {
  const qs = new URLSearchParams({ a, b, range });
  try {
    const payload = await fetchJson<ComparePayload>(`/api/v1/compare?${qs.toString()}`);
    return { data: payload, live: true };
  } catch {
    return { data: buildPreviewCompare(a, b, range), live: false };
  }
}

export async function getPipelineStatus(): Promise<FetchResult<PipelineStatusPayload>> {
  try {
    const payload = await fetchJson<PipelineStatusPayload>('/api/v1/status');
    return { data: payload, live: true };
  } catch {
    return { data: buildPreviewStatus(), live: false };
  }
}
