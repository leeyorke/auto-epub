// 唯一 fetch 入口：路径拼装与错误口径收口一处。
// 浏览器看到的 /api/* 由 Next rewrites 同源转发到 FastAPI（6680）。

async function parseError(resp: Response): Promise<Error> {
  let detail = `请求失败（HTTP ${resp.status}）`;
  try {
    const data = (await resp.json()) as { detail?: unknown };
    if (typeof data?.detail === "string" && data.detail) detail = data.detail;
    else if (data?.detail != null) detail = JSON.stringify(data.detail);
  } catch {
    // 非 JSON 错误体：用状态码兜底
  }
  return new Error(detail);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, init);
  if (!resp.ok) throw await parseError(resp);
  return (await resp.json()) as T;
}

const jsonInit = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  health: () => request<{ status: string }>("/api/health"),

  listProviders: () =>
    request<{ providers: import("./types").ProviderPublic[] }>("/api/providers"),
  createProvider: (body: import("./types").ProviderCreate) =>
    request<import("./types").ProviderPublic>("/api/providers", jsonInit("POST", body)),
  updateProvider: (id: string, body: import("./types").ProviderUpdate) =>
    request<import("./types").ProviderPublic>(`/api/providers/${id}`, jsonInit("PATCH", body)),
  deleteProvider: (id: string) =>
    request<{ ok: boolean }>(`/api/providers/${id}`, { method: "DELETE" }),
  activateProvider: (id: string) =>
    request<import("./types").ProviderPublic>(`/api/providers/${id}/activate`, {
      method: "POST",
    }),
  testProvider: (id: string) =>
    request<import("./types").ProviderTestResult>(`/api/providers/${id}/test`, {
      method: "POST",
    }),
  importEnvProvider: () =>
    request<import("./types").ProviderPublic>("/api/providers/import-env", {
      method: "POST",
    }),

  listBatches: () =>
    request<{ batches: import("./types").BatchPublic[] }>("/api/batches"),
  getBatch: (id: string) => request<import("./types").BatchPublic>(`/api/batches/${id}`),
  getJob: (id: string) => request<import("./types").JobPublic>(`/api/jobs/${id}`),

  createBatch: (form: FormData) =>
    request<import("./types").BatchPublic>("/api/batches", {
      method: "POST",
      body: form,
    }),

  cancelJob: (id: string) =>
    request<import("./types").JobPublic>(`/api/jobs/${id}/cancel`, { method: "POST" }),
  retryJob: (id: string) =>
    request<import("./types").JobPublic>(`/api/jobs/${id}/retry`, { method: "POST" }),
  clearJobCache: (id: string) =>
    request<{ ok: boolean; cache_key: string }>(`/api/jobs/${id}/clear-cache`, {
      method: "POST",
    }),

  jobLog: (id: string, tail = 200) =>
    request<import("./types").LogTailPublic>(`/api/jobs/${id}/log?tail=${tail}`),

  downloadUrl: (id: string) => `/api/jobs/${id}/download`,
};

export function jobEventsUrl(jobId: string, after = 0): string {
  return `/api/jobs/${jobId}/events?after=${after}`;
}
