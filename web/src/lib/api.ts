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

  jobEventHistory: (id: string, after = 0, limit = 200) =>
    request<import("./types").EventHistoryPublic>(
      `/api/jobs/${id}/events/history?after=${after}&limit=${limit}`,
    ),

  downloadUrl: (id: string) => `/api/jobs/${id}/download`,
};

// SSE 事件流基址：直连后端（6680）而非走 Next rewrites——代理对流式响应
// 的缓冲会让事件憋到任务结束才一次性下发（见 docs/2026-12-11-feature-improve.md
// P1 定案记录）。NEXT_PUBLIC_* 在构建期注入；缺省回落本机默认端口。自建的
// 非默认 API 端口需在 build 前设 NEXT_PUBLIC_AUTO_EPUB_API_URL，否则事件
// 面板自动回落历史轮询兜底（功能不丢，只是多 ~3 秒延迟）。
const SSE_BASE_URL =
  process.env.NEXT_PUBLIC_AUTO_EPUB_API_URL ?? "http://127.0.0.1:6680";

export function jobEventsUrl(jobId: string, after = 0): string {
  return `${SSE_BASE_URL}/api/jobs/${jobId}/events?after=${after}`;
}
