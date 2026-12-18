export type Surface = "consola" | "globo" | "blackboard" | "interceptor";

export interface Scope {
  domains: string[];
  ips: string[];
  urls: string[];
  notes?: string;
}

export interface CaseCounts {
  assets: number;
  findings: number;
  evidence: number;
  flows: number;
  intruder_runs: number;
}

export interface CaseItem {
  id: string;
  name: string;
  slug: string;
  status: string;
  mode: string;
  scope: Scope;
  opencode_session: string | null;
  notes?: string | null;
  created_at?: string;
  updated_at?: string;
  counts?: CaseCounts;
}

export interface Asset {
  id: string;
  case_id: string;
  kind: string;
  value: string;
  label?: string | null;
  lat?: number | null;
  lon?: number | null;
  attrs?: Record<string, unknown>;
  first_seen?: string;
}

export interface Finding {
  id: string;
  case_id: string;
  title: string;
  severity?: string | null;
  klass?: string | null;
  confidence?: string | null;
  status: string;
  body?: string | null;
  asset_ids?: string[];
  evidence?: Evidence[];
  created_at?: string;
}

export interface Evidence {
  id: string;
  case_id: string;
  finding_id?: string | null;
  kind: string;
  source?: string | null;
  sha256?: string | null;
  path?: string | null;
  body?: string | null;
  attrs?: Record<string, unknown>;
  captured_at?: string;
}

export interface Flow {
  id: number;
  case_id: string;
  intruder_run_id?: string | null;
  upstream_host: string;
  scheme: string;
  method: string;
  url: string;
  req_headers?: Record<string, string>;
  req_body?: string | null;
  req_sha256?: string | null;
  status?: number | null;
  res_headers?: Record<string, string>;
  res_body?: string | null;
  res_sha256?: string | null;
  size: number;
  duration_ms: number;
  tags: string[];
  captured_at: string;
}

export interface Run {
  id: number;
  case_id: string;
  session_id?: string | null;
  intent?: string | null;
  tool: string;
  argv: string[];
  decision: string;
  noise: string;
  status: string;
  exit_code?: number | null;
  output?: string | null;
  error?: string | null;
  reason?: string | null;
  started_at?: string;
  finished_at?: string;
}

export interface IntruderRun {
  id: string;
  case_id: string;
  flow_id?: number | null;
  status: string;
  requests: number;
  stopped?: string | null;
  approved_by?: string | null;
  plan_sha256: string;
  plan?: Record<string, unknown> | null;
  result_summary?: Record<string, unknown>;
  started_at?: string;
  finished_at?: string;
  created_at?: string;
}

export interface BoardCard {
  id: string;
  title: string;
  body: string;
  kind: string;
  x: number;
  y: number;
  w?: number;
  h?: number;
  source?: string;
  asset_id?: string;
  finding_id?: string;
  flow_id?: number;
  severity?: string;
}

export interface BoardLink {
  id?: string;
  from: string;
  to: string;
  label?: string;
}

export interface BoardData {
  cards: BoardCard[];
  links: BoardLink[];
  viewport?: { x: number; y: number; zoom: number };
}

export interface Layer {
  id: string;
  label: string;
  source: string;
  count: number;
  ready: boolean;
  detail: string;
}

export interface GeoFeature {
  id: string;
  layer: string;
  kind: string;
  value: string;
  label: string;
  lat: number;
  lon: number;
  props: Record<string, unknown>;
}

export interface DesktopInfo {
  label: string;
  host: string;
  port: number;
  open: boolean;
  url: string | null;
  note: string;
}

export interface StatusInfo {
  app: string;
  version: string;
  host: string;
  port: number;
  database: { ok: boolean; server?: string; postgis?: string; detail?: string };
  tor: {
    available: boolean;
    bootstrapped: boolean;
    socks: boolean;
    detail: string;
    exit_ip?: string | null;
    socks_port?: number;
  };
  netns: { ready: boolean; detail: string };
  opencode: { ok: boolean; version?: string; detail?: string; pid?: number };
  proxy: {
    available: boolean;
    running: boolean;
    host: string;
    port: number;
    mode?: string | null;
    detail: string;
    ca?: boolean;
    ca_url?: string;
  };
  desktop: DesktopInfo;
}

export interface ConsoleMessage {
  id?: string;
  at?: string;
  role: "user" | "assistant" | "system";
  text?: string;
  reasoning?: string;
  tools?: Array<{ id?: string; name?: string; status?: string; input?: unknown; output?: unknown }>;
  finish?: string;
  model?: unknown;
  cost?: unknown;
  tokens?: unknown;
  kind?: string;
}
