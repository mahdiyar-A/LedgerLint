import type { View, Lineage, ExportManifest, ExportTarget, Recipe, CustomRecipe } from "./types";

export class ApiError extends Error {
  status: number;
  code: string;
  /** Some refusals carry the updated session (the refusal is in the audit trail). */
  envelope?: Envelope;
  constructor(status: number, code: string, message: string, envelope?: Envelope) {
    super(message);
    this.status = status;
    this.code = code;
    this.envelope = envelope;
  }
}

export type Envelope<T = object> = { token: string; view: View } & T;

async function parse<T>(res: Response): Promise<T> {
  let body: unknown = null;
  const text = await res.text();
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!res.ok) {
    const detail = (body as { detail?: unknown } | null)?.detail;
    if (detail && typeof detail === "object" && "code" in detail) {
      const d = detail as { code: string; message?: string };
      const b = body as { token?: unknown; view?: unknown };
      const env = typeof b.token === "string" && b.view && typeof b.view === "object" ? (b as Envelope) : undefined;
      throw new ApiError(res.status, String(d.code), String(d.message ?? ""), env);
    }
    if (typeof detail === "string") throw new ApiError(res.status, `HTTP_${res.status}`, detail);
    if (Array.isArray(detail)) {
      throw new ApiError(res.status, "VALIDATION_ERROR", detail.map((d) => (d as { msg?: string }).msg ?? JSON.stringify(d)).join("; "));
    }
    throw new ApiError(res.status, `HTTP_${res.status}`, text.slice(0, 300) || res.statusText || "Request failed");
  }
  if (body === null) throw new ApiError(res.status, "BAD_RESPONSE", "Server returned an empty or non-JSON response.");
  return body as T;
}

async function request<T>(path: string, init: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, init);
  } catch (e) {
    throw new ApiError(0, "NETWORK_ERROR", `Could not reach the LedgerLint API (${(e as Error).message}).`);
  }
  return parse<T>(res);
}

export function postJson<T = object>(path: string, body: unknown): Promise<Envelope<T>> {
  return request<Envelope<T>>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body ?? {}),
  });
}

export function postForm<T = object>(path: string, form: FormData): Promise<Envelope<T>> {
  return request<Envelope<T>>(path, { method: "POST", body: form });
}

export type Health = { ok: boolean; ai: { available: boolean; provider: string; models: Record<string, string> }; signing: string };

export const api = {
  health: () => request<Health>("/api/health", { method: "GET" }),
  newSession: () => postJson("/api/session/new", {}),
  demo: () => postJson("/api/session/demo", {}),
  view: (token: string) => postJson("/api/view", { token }),
  uploadFiles: (token: string, files: File[]) => {
    const f = new FormData();
    f.append("token", token);
    files.forEach((file) => f.append("files", file, file.name));
    return postForm("/api/files", f);
  },
  removeFile: (token: string, file_id: string) => postJson("/api/files/remove", { token, file_id }),
  settings: (token: string, settings: Record<string, unknown>) => postJson("/api/settings", { token, settings }),
  proposeMapping: (token: string, sheet_ids?: string[]) =>
    postJson("/api/mapping/propose", sheet_ids ? { token, sheet_ids } : { token }),
  updateMapping: (token: string, sheet_id: string, recipe: Recipe) => postJson("/api/mapping/update", { token, sheet_id, recipe }),
  commitMapping: (token: string) => postJson("/api/mapping/commit", { token }),
  investigate: (token: string, finding_ids?: string[]) =>
    postJson("/api/investigate", finding_ids ? { token, finding_ids } : { token }),
  createProposal: (token: string, finding_id: string, option_id: string, params?: Record<string, unknown>) =>
    postJson<{ proposal_id: string }>("/api/proposals/create", params ? { token, finding_id, option_id, params } : { token, finding_id, option_id }),
  approve: (token: string, proposal_id: string, note?: string, override_reason?: string) =>
    postJson("/api/proposals/approve", { token, proposal_id, note: note || undefined, override_reason: override_reason || undefined }),
  reject: (token: string, proposal_id: string, note?: string) => postJson("/api/proposals/reject", { token, proposal_id, note: note || undefined }),
  defer: (token: string, finding_id: string, note: string) => postJson("/api/findings/defer", { token, finding_id, note }),
  undo: (token: string, change_id: string) => postJson("/api/changes/undo", { token, change_id }),
  qbo: (token: string, body: { date_format?: string; account_overrides?: Record<string, { type: string; detail: string }> }) =>
    postJson("/api/destination/qbo", { token, ...body }),
  customTemplateFile: (token: string, file: File, name: string) => {
    const f = new FormData();
    f.append("token", token);
    f.append("file", file, file.name);
    f.append("name", name);
    return postForm("/api/destination/custom/template", f);
  },
  customTemplateColumns: (token: string, columns: string[], name: string) => {
    const f = new FormData();
    f.append("token", token);
    f.append("columns", JSON.stringify(columns));
    f.append("name", name);
    return postForm("/api/destination/custom/template", f);
  },
  customRecipe: (token: string, recipe: CustomRecipe) => postJson<{ preview: unknown }>("/api/destination/custom/recipe", { token, recipe }),
  exportZip: (token: string, target: ExportTarget, mode: "ready" | "draft") =>
    postJson<{ filename: string; zip_b64: string; manifest: ExportManifest }>("/api/export", { token, target, mode }),
  lineage: (token: string, rid: string) => postJson<{ lineage: Lineage }>("/api/lineage", { token, rid }),
};

export function downloadBase64Zip(b64: string, filename: string) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const blob = new Blob([bytes], { type: "application/zip" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename || "ledgerlint-export.zip";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
