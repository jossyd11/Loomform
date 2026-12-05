// One small client for the Loomform API. Cookies carry the session; the
// X-Requested-With header is the CSRF guard the server insists on.

export interface Limits { daily_jobs: number; daily_gpu_seconds: number; max_active_jobs: number; storage_bytes: number }
export interface Usage { jobs_today: number; gpu_seconds_today: number; active_jobs: number; storage_bytes: number }
export interface Me {
  id: string; email: string; is_admin: boolean; limits: Limits; usage: Usage;
  upload: { max_bytes: number; max_prompt_chars: number };
  backends: string[]; default_backend: string;
}
export interface AssetInfo { id: string; kind: "glb" | "passport" | "cutout" | string; content_type: string; size: number }
export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";
export interface Job {
  id: string; status: JobStatus; stage: string; progress: number; input_type: "image" | "text";
  prompt: string | null; backend: string; seed: number; error: string | null;
  created_at: string; finished_at: string | null; gpu_seconds_used: number; assets: AssetInfo[];
}
export interface AdminUser { id: string; email: string; is_admin: boolean; is_active: boolean; limits: Limits; usage: Usage }
export interface InviteRow { id: string; email: string | null; expires_at: string; used: boolean; revoked: boolean }

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export function errorMessage(body: unknown, status: number): string {
  const d = (body as { detail?: unknown } | null)?.detail;
  if (typeof d === "string") return d;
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

export const api = {
  me: () => request<Me>("GET", "/api/auth/me"),
  login: (email: string, password: string) => request<Me>("POST", "/api/auth/login", null, { email, password }),
  register: (email: string, password: string, invite_code: string) =>
    request<Me>("POST", "/api/auth/register", null, { email, password, invite_code }),
  logout: () => request<{ ok: true }>("POST", "/api/auth/logout"),
  jobs: () => request<Job[]>("GET", "/api/jobs"),
  job: (id: string) => request<Job>("GET", `/api/jobs/${id}`),
  createJob: (input: { file?: File; prompt?: string; seed?: number; backend?: string }) => {
    const f = new FormData();
    if (input.file) f.set("file", input.file);
    if (input.prompt) f.set("prompt", input.prompt);
    if (input.seed !== undefined) f.set("seed", String(input.seed));
    if (input.backend) f.set("backend", input.backend);
    return request<Job>("POST", "/api/jobs", f);
  },
  cancel: (id: string) => request<Job>("POST", `/api/jobs/${id}/cancel`),
  remove: (id: string) => request<void>("DELETE", `/api/jobs/${id}`),
  assetUrl: (id: string) => `/api/assets/${id}`,
  assetBlob: async (id: string): Promise<Blob> => {
    const res = await fetch(`/api/assets/${id}`, { credentials: "same-origin" });
    if (!res.ok) throw new ApiError(res.status, "Could not download the file.");
    return res.blob();
  },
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

/** Backends that take an image only. Text input arrives in Phase 2. */
export const imageOnly = (backend: string) => backend !== "fake";
export const isActive = (j: Job) => j.status === "queued" || j.status === "running";
export const formatBytes = (n: number) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`);
