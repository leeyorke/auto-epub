"use client";

import { useCallback, useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { ProviderPublic } from "@/lib/types";

interface FormState {
  name: string;
  base_url: string;
  api_key: string;
  model: string;
}

const EMPTY_FORM: FormState = { name: "", base_url: "", api_key: "", model: "" };

function testMessage(result: { ok: boolean; error_kind: string | null; status: number | null }): string {
  if (result.ok) return `连通性正常（HTTP ${result.status}）`;
  switch (result.error_kind) {
    case "auth":
      return `鉴权失败（HTTP ${result.status}）：请检查 API Key 是否正确、是否已过期。`;
    case "unsupported":
      return `端点不支持 /models（HTTP ${result.status}）：不一定是配置错误，保存后可直接发起小体积翻译验证。`;
    case "unreachable":
      return "网络不可达：请检查 base_url 是否正确、服务是否可达（代理/防火墙）。";
    default:
      return "连通性测试失败，请检查配置。";
  }
}

export default function ProvidersPage() {
  const [providers, setProviders] = useState<ProviderPublic[]>([]);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    try {
      const data = await api.listProviders();
      setProviders(data.providers);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const run = async (fn: () => Promise<void>, successMsg?: string) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await fn();
      if (successMsg) setNotice(successMsg);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const startEdit = (p: ProviderPublic) => {
    setEditingId(p.id);
    setForm({ name: p.name, base_url: p.base_url, api_key: "", model: p.model });
    setNotice(null);
  };

  const submitForm = async () => {
    if (editingId) {
      // 编辑时 api_key 留空 = 不换（与后端约定一致）
      await run(
        async () => {
          await api.updateProvider(editingId, {
            name: form.name,
            base_url: form.base_url,
            api_key: form.api_key.trim() ? form.api_key : "",
            model: form.model,
          });
        },
        "已保存。已排队/运行中的任务仍用原供应商配置，从下一次新建任务起生效。",
      );
    } else {
      await run(
        async () => {
          await api.createProvider(form);
        },
        "已创建。将从下一次新建任务起生效。",
      );
    }
    setEditingId(null);
    setForm(EMPTY_FORM);
  };

  const onTest = async (p: ProviderPublic) => {
    setBusy(true);
    try {
      const result = await api.testProvider(p.id);
      setTestResults((prev) => ({ ...prev, [p.id]: testMessage(result) }));
    } catch (e) {
      setTestResults((prev) => ({
        ...prev,
        [p.id]: e instanceof Error ? e.message : String(e),
      }));
    } finally {
      setBusy(false);
    }
  };

  const onDelete = async (p: ProviderPublic) => {
    if (!window.confirm(`确定删除供应商「${p.name}」吗？`)) return;
    await run(async () => {
      await api.deleteProvider(p.id);
    }, "已删除。");
    if (editingId === p.id) {
      setEditingId(null);
      setForm(EMPTY_FORM);
    }
  };

  return (
    <>
      <h1>供应商设置</h1>
      <p className="muted">
        Key 只保存在后端（<code>~/.auto-epub/providers.json</code>），页面上只显示掩码。
        设为默认只影响之后新建的批次，已排队任务钉住的供应商不变。
      </p>
      {error && <div className="error-box">{error}</div>}
      {notice && <div className="warn-box">{notice}</div>}

      {providers.length === 0 ? (
        <div className="card">
          <p>还没有任何供应商档案。</p>
          <div className="actions">
            <button
              className="primary"
              disabled={busy}
              onClick={() =>
                void run(async () => {
                  await api.importEnvProvider();
                }, "已把 ~/.auto-epub/.env 导入为默认档案。")
              }
            >
              导入现有 .env 为默认档案
            </button>
          </div>
          <p className="muted">若本机还没有 .env，请在下方表单里新建一个档案。</p>
        </div>
      ) : (
        <table>
          <thead>
            <tr>
              <th>名称</th>
              <th>Base URL</th>
              <th>模型</th>
              <th>Key</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {providers.map((p) => (
              <tr key={p.id}>
                <td>
                  {p.name}
                  {p.is_active ? "（默认）" : ""}
                  {testResults[p.id] && <div className="muted">{testResults[p.id]}</div>}
                </td>
                <td style={{ wordBreak: "break-all" }}>{p.base_url}</td>
                <td>{p.model}</td>
                <td>{p.masked_key}</td>
                <td>
                  <span className="actions">
                    {!p.is_active && (
                      <button
                        disabled={busy}
                        onClick={() =>
                          void run(async () => {
                            await api.activateProvider(p.id);
                          }, "已设为默认供应商（仅影响之后新建的批次）。")
                        }
                      >
                        设为默认
                      </button>
                    )}
                    <button disabled={busy} onClick={() => void onTest(p)}>
                      测试连通性
                    </button>
                    <button disabled={busy} onClick={() => startEdit(p)}>
                      编辑
                    </button>
                    <button className="danger" disabled={busy} onClick={() => void onDelete(p)}>
                      删除
                    </button>
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h2>{editingId ? "编辑供应商" : "新建供应商"}</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submitForm();
        }}
      >
        <div className="field">
          <label htmlFor="name">名称</label>
          <input
            id="name"
            type="text"
            required
            placeholder="如：StepFun / DeepSeek / 本地 Ollama"
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
          />
        </div>
        <div className="field">
          <label htmlFor="base_url">Base URL（OpenAI 兼容）</label>
          <input
            id="base_url"
            type="url"
            required
            placeholder="https://api.example.com/v1"
            value={form.base_url}
            onChange={(e) => setForm({ ...form, base_url: e.target.value })}
          />
        </div>
        <div className="field">
          <label htmlFor="api_key">API Key{editingId ? "（留空表示不换）" : ""}</label>
          <input
            id="api_key"
            type="password"
            required={!editingId}
            autoComplete="off"
            placeholder={editingId ? "留空不换" : "sk-…"}
            value={form.api_key}
            onChange={(e) => setForm({ ...form, api_key: e.target.value })}
          />
        </div>
        <div className="field">
          <label htmlFor="model">模型名</label>
          <input
            id="model"
            type="text"
            required
            placeholder="如：step-3.5-flash"
            value={form.model}
            onChange={(e) => setForm({ ...form, model: e.target.value })}
          />
        </div>
        <div className="actions">
          <button type="submit" className="primary" disabled={busy}>
            {busy ? "保存中…" : editingId ? "保存修改" : "新建档案"}
          </button>
          {editingId && (
            <button
              type="button"
              onClick={() => {
                setEditingId(null);
                setForm(EMPTY_FORM);
              }}
            >
              取消编辑
            </button>
          )}
        </div>
      </form>
    </>
  );
}
