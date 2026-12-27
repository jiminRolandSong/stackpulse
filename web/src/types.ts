export type RangeKey = '7d' | '30d' | '90d';

export type DqStatus = 'ok' | 'warn' | 'degraded' | 'inconclusive';

export type QuadrantKey =
  | 'breakout'
  | 'hype_heavy'
  | 'quiet_workhorse'
  | 'emerging'
  | 'insufficient_data';

export type GithubMetricKey = 'star_count' | 'unique_contributors' | 'code_event_count';

export interface ProjectPoint {
  project_id: string;
  display_name: string;
  category: string;
  hype_score: number | null;
  adoption_score: number | null;
  quadrant: QuadrantKey;
  scorecard_score: number | null;
  open_advisories: number | null;
  dq_status: DqStatus;
}

export interface GithubPoint {
  date_day: string;
  star_count: number;
  fork_count: number;
  code_event_count: number;
  issue_count: number;
  release_count: number;
  unique_contributors: number | null;
}

export interface PackagePoint {
  date_day: string;
  registry: string;
  package_name: string;
  downloads_daily: number | null;
  downloads_total: number | null;
}

export interface SocialPoint {
  date_day: string;
  source: string;
  mentions: number;
}

export interface DqCheck {
  window_date: string;
  source: string;
  metric_name: string;
  observed_value: number | null;
  reference_value: number | null;
  completeness_ratio: number | null;
  status: DqStatus;
  notes: string | null;
}

export interface ProjectTimeseriesPayload {
  project: {
    project_id: string;
    display_name: string;
    category: string;
  };
  range: RangeKey;
  github: GithubPoint[];
  packages: PackagePoint[];
  social: SocialPoint[];
  data_quality: DqCheck[];
}

export interface ComparePayload {
  range: RangeKey;
  left: ProjectTimeseriesPayload;
  right: ProjectTimeseriesPayload;
}

export interface JobStatusRow {
  job_name: string;
  cursor_time: string | null;
  last_run_ended_at: string | null;
  last_status: string | null;
  rows_processed: number;
  last_error: string | null;
  lag_seconds: number | null;
}

export interface PipelineStatusPayload {
  generated_at: string;
  jobs: JobStatusRow[];
  data_quality_7d: Record<string, number>;
}
