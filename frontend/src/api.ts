// One small client for the Loomform API. Cookies carry the session; the
// X-Requested-With header is the CSRF guard the server insists on.

export interface Limits { daily_jobs: number; daily_gpu_seconds: number; max_active_jobs: number; storage_bytes: number }
export interface Usage { jobs_today: number; gpu_seconds_today: number; active_jobs: number; storage_bytes: number; awaiting_jobs?: number }
export interface Features {
  finish: boolean; props: boolean; video: boolean;
  concept_backends: string[]; code_backends: string[]; depth_backends: string[];
}
export interface Me {
  id: string; email: string; is_admin: boolean; limits: Limits; usage: Usage;
  upload: { max_bytes: number; max_prompt_chars: number };
  backends: string[]; default_backend: string;
  backend_info: Record<string, { accepts_text: boolean }>;
  features: Features;
}
export interface AssetInfo { id: string; kind: string; content_type: string; size: number }
export type JobStatus = "queued" | "running" | "awaiting_approval" | "succeeded" | "failed" | "cancelled";
export type JobKind = "mesh" | "text3d" | "finish" | "code" | "parallax" | "props";
export interface Job {
  id: string; kind: JobKind; parent_job_id: string | null; status: JobStatus; stage: string; progress: number;
  input_type: "image" | "text"; prompt: string | null; backend: string; seed: number; params: Record<string, unknown>; input_asset_id: string | null;
  error: string | null; created_at: string; finished_at: string | null; gpu_seconds_used: number; assets: AssetInfo[];
}
export interface AdminUser { id: string; email: string; is_admin: boolean; is_active: boolean; limits: Limits; usage: Usage }
export interface InviteRow { id: string; email: string | null; expires_at: string; used: boolean; revoked: boolean }
export interface TokenRow { id: string; name: string; prefix: string; created_at: string; expires_at: string | null; last_used_at: string | null; revoked: boolean }
export interface WindResult {
  wind_ms: number; verdict: string; detached: string[]; intact: string[]; max_displacement_m: number; breaking_wind_ms: number | null;
  events: { t: number; wind_ms: number; kind: string; parts: string[] }[];
  frames: { t: number; parts: Record<string, number[]> }[];
}
export interface RouteHint { route: "mesh" | "code"; score: number; reason: string }

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export function errorMessage(body: unknown, status: number): string {
  const d = (body as { detail?: unknown } | null)?.detail;
  if (typeof d === "string") return d;
  if (d && typeof d === "object" && !Array.isArray(d)) {
    const o = d as { message?: string; errors?: string[] };
    return [o.message, ...(o.errors ?? [])].filter(Boolean).join(" ");
  }
  if (Array.isArray(d) && d.length) {
    const first = d[0] as { msg?: string };
    return first.msg ?? "The request was not valid.";
  }
  return `Request failed (${status}).`;
}

async function request<T>(method: string, path: string, body?: BodyInit | null, json?: unknown): Promise<T> {
  const headers: Record<string, string> = { "X-Requested-With": "loomform" };
  let payload = body ?? undefined;
  if (json !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(json); }
  const res = await fetch(path, { method, headers, body: payload, credentials: "same-origin" });
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, errorMessage(data, res.status));
  return data as T;
}

function form(fields: Record<string, string | number | File | undefined | null>): FormData {
  const f = new FormData();
  for (const [k, v] of Object.entries(fields)) if (v !== undefined && v !== null && v !== "") f.set(k, v instanceof File ? v : String(v));
  return f;
}

export const api = {
  me: () => request<Me>("GET", "/api/auth/me"),
  login: (email: string, password: string) => request<Me>("POST", "/api/auth/login", null, { email, password }),
  register: (email: string, password: string, invite_code: string) =>
    request<Me>("POST", "/api/auth/register", null, { email, password, invite_code }),
  logout: () => request<{ ok: true }>("POST", "/api/auth/logout"),
  jobs: () => request<Job[]>("GET", "/api/jobs"),
  job: (id: string) => request<Job>("GET", `/api/jobs/${id}`),
  createJob: (input: { file?: File; prompt?: string; seed?: number; backend?: string; concept_backend?: string }) =>
    request<Job>("POST", "/api/jobs", form(input)),
  approve: (id: string, index: number) => request<Job>("POST", `/api/jobs/${id}/approve`, null, { index }),
  regenerate: (id: string) => request<Job>("POST", `/api/jobs/${id}/concepts/regenerate`),
  cancel: (id: string) => request<Job>("POST", `/api/jobs/${id}/cancel`),
  remove: (id: string) => request<void>("DELETE", `/api/jobs/${id}`),
  finish: (id: string, options: Record<string, unknown> = {}) => request<Job>("POST", `/api/jobs/${id}/finish`, null, options),
  props: (id: string, options: Record<string, unknown> = {}) => request<Job>("POST", `/api/jobs/${id}/props`, null, options),
  windTest: (id: string, wind_ms: number, duration = 6) => request<WindResult>("POST", `/api/jobs/${id}/wind-test`, null, { wind_ms, duration }),
  createCode: (input: { file?: File; prompt?: string }) => request<Job>("POST", "/api/code", form(input)),
  saveCode: (id: string, code: string) => request<{ revision: number }>("POST", `/api/jobs/${id}/code`, null, { code }),
  review: (id: string, approved: boolean, notes: string) => request<Job>("POST", `/api/jobs/${id}/review`, null, { approved, notes }),
  createParallax: (input: { file?: File; parent_job_id?: string; options?: Record<string, unknown> }) =>
    request<Job>("POST", "/api/parallax", form({ file: input.file, parent_job_id: input.parent_job_id, options: JSON.stringify(input.options ?? {}) })),
  suggestRoute: (file: File) => request<RouteHint>("POST", "/api/suggest-route", form({ file })),
  tokens: () => request<TokenRow[]>("GET", "/api/tokens"),
  createToken: (name: string, days_valid = 90) => request<{ id: string; token: string }>("POST", "/api/tokens", null, { name, days_valid }),
  revokeToken: (id: string) => request<void>("DELETE", `/api/tokens/${id}`),
  assetUrl: (id: string) => `/api/assets/${id}`,
  assetBlob: async (id: string): Promise<Blob> => {
    const res = await fetch(`/api/assets/${id}`, { credentials: "same-origin" });
    if (!res.ok) throw new ApiError(res.status, "Could not download the file.");
    return res.blob();
  },
  assetText: async (id: string): Promise<string> => (await api.assetBlob(id)).text(),
  assetJson: async <T,>(id: string): Promise<T> => JSON.parse(await (await api.assetBlob(id)).text()) as T,
  admin: {
    users: () => request<AdminUser[]>("GET", "/api/admin/users"),
    invites: () => request<InviteRow[]>("GET", "/api/admin/invites"),
    createInvite: (email: string | null, days_valid: number) =>
      request<{ id: string; code: string; email: string | null; expires_at: string }>("POST", "/api/admin/invites", null, { email, days_valid }),
    revokeInvite: (id: string) => request<void>("DELETE", `/api/admin/invites/${id}`),
    gpuStop: () => request<{ stopped: boolean; forced_by_environment: boolean }>("GET", "/api/admin/gpu-stop"),
    setGpuStop: (stopped: boolean) => request<{ stopped: boolean; forced_by_environment: boolean }>("POST", "/api/admin/gpu-stop", null, { stopped }),
  },
};

/** Queued or running: the page should keep polling. */
export const isActive = (j: Job) => j.status === "queued" || j.status === "running";
/** A finished or paused job nobody is working on. */
export const isDone = (j: Job) => j.status === "succeeded";
/** Backends that cannot start from text alone. Text then goes through concept pictures. */
export const imageOnly = (me: Me, backend: string) => me.backend_info?.[backend]?.accepts_text === false;
export const formatBytes = (n: number) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`);
export const latest = (job: Job, kind: string) => [...job.assets].reverse().find((a) => a.kind === kind) ?? null;
export const all = (job: Job, kind: string) => job.assets.filter((a) => a.kind === kind);
export const KIND_LABEL: Record<JobKind, string> = { mesh: "3D model", text3d: "3D from text", finish: "Finishing", code: "Code model", parallax: "Parallax video", props: "Breakable props" };
