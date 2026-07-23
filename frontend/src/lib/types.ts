export type Role = 'owner' | 'editor' | 'viewer';

export interface User {
  id: number;
  email: string;
  name: string;
}

export interface Project {
  id: number;
  name: string;
  description: string | null;
  owner_id: number;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
  role: Role;
  chat_count: number;
  tags: string[];
}

export interface Member {
  user_id: number;
  email: string;
  name: string;
  role: Role;
}

export interface FilterSpec {
  date_range?: { from?: string; to?: string };
  filters: Record<string, string[]>;
  keyword?: string;
}

export interface Chat {
  id: number;
  project_id: number;
  created_by: number;
  title: string;
  filter_spec: FilterSpec;
  created_at: string;
  updated_at: string;
}

export interface ChartSpec {
  type: 'line' | 'bar' | 'grouped_bar' | 'stat';
  x?: string;
  y?: string;
  series?: string;
  value_key?: string;
}

export interface Source {
  video_id: number;
  snippet: string;
  client_name?: string | null;
  project_name?: string | null;
  category?: string | null;
  retailer?: string | null;
  country?: string | null;
  fielding_type?: string | null;
  date_added?: string | null;
  video_path?: string | null;
  rerank_score?: number;
}

export interface ResultSnapshot {
  sql?: string;
  columns?: string[];
  rows?: Record<string, any>[];
  sources?: Source[];
  suggestions?: string[];
}

export type MessageKind = 'answer' | 'critique' | 'defense' | 'correction' | null;
export type Verdict = 'approved' | 'reservation' | 'disagree';

export interface Message {
  id: number;
  chat_id: number;
  role: 'user' | 'assistant';
  content: string;
  generated_sql?: string | null;
  result_snapshot?: ResultSnapshot | null;
  chart_spec?: ChartSpec | null;
  error?: string | null;
  created_at: string;
  kind?: MessageKind;
  parent_id?: number | null;
  feedback_verdict?: Verdict | null;
}

export interface FacetValue {
  value: string;
  count: number;
}

export interface VideoAvailability {
  available: boolean;
  url: string | null;
}
