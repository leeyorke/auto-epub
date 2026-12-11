"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { BookOpen, Eye, EyeOff, FlaskConical, Pencil } from "lucide-react";

import { ProviderAvatar } from "@/components/Cover";
import { ConfirmPopover } from "@/components/Overlays";
import { saveProviderTest } from "@/components/Header";
import { useToast } from "@/components/Toast";
import { api } from "@/lib/api";
import type { ProviderPublic, ProviderTestResult } from "@/lib/types";

interface FormState {
  name: string;
  base_url: string;
  api_key: string;
  model: string;
}

const EMPTY_FORM: FormState = { name: "", base_url: "", api_key: "", model: "" };

/** 预设一键填充（DESIGN §8.2）：只填 Base URL 与建议名称，光标跳到 API Key。 */
const PRESETS = [
  { name: "OpenRouter", base_url: "https://openrouter.ai/api/v1" },
  { name: "DeepSeek", base_url: "https://api.deepseek.com/v1" },
  { name: "StepFun", base_url: "https://api.stepfun.com/v1" },
  { name: "SiliconFlow", base_url: "https://api.siliconflow.cn/v1" },
  { name: "本地 Ollama", base_url: "http://127.0.0.1:11434/v1" },
];

interface TestEntry {
  ok: boolean;
  status: number | null;
  /** 客户端实测往返耗时（后端不返回延迟，前端量得到） */
  ms: number;
  message: string;
  ts: number;
}

function testMessage(result: ProviderTestResult): string {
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
  const toast = useToast();
  const [providers, setProviders] = useState<ProviderPublic[]>([]);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [busy, setBusy] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, TestEntry>>({});
  const [showKey, setShowKey] = useState(false);
  const keyInputRef = useRef<HTMLInputElement>(null);
  const formRef = useRef<HTMLFormElement>(null);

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
    try {
      await fn();
      if (successMsg) toast(successMsg);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const recordTest = (id: string, entry: TestEntry) => {
    setTestResults((prev) => ({ ...prev, [id]: entry }));
    saveProviderTest(id, { ok: entry.ok, status: entry.status, ts: entry.ts });
  };

  const doTest = async (id: string) => {
    setTestingId(id);
    try {
      const t0 = performance.now();
      const result = await api.testProvider(id);
      const ms = Math.max(1, Math.round(performance.now() - t0));
      const message = testMessage(result);
      recordTest(id, { ok: result.ok, status: result.status, ms, message, ts: Date.now() });
      toast(result.ok ? `连通成功 · ${ms} ms` : message);
    } catch (e) {
      const message = e instanceof Error ? e.message : String(e);
      recordTest(id, { ok: false, status: null, ms: 0, message, ts: Date.now() });
      toast(message);
    } finally {
      setTestingId(null);
    }
  };

  const startEdit = (p: ProviderPublic) => {
    setEditingId(p.id);
    setForm({ name: p.name, base_url: p.base_url, api_key: "", model: p.model });
    setShowKey(false);
    requestAnimationFrame(() => {
      formRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  };

  const cancelEdit = () => {
    setEditingId(null);
    setForm(EMPTY_FORM);
  };

  /** 保存并返回供应商 id（新建走 create、编辑走 update）；API Key 留空 = 不换（与后端约定一致）。 */
  const doSave = async (): Promise<string> => {
    if (editingId) {
      await api.updateProvider(editingId, {
        name: form.name,
        base_url: form.base_url,
        api_key: form.api_key.trim() ? form.api_key : "",
        model: form.model,
      });
      return editingId;
    }
    const created = await api.createProvider(form);
    return created.id;
  };

  const submitForm = async (testAfterSave: boolean) => {
    setBusy(true);
    setError(null);
    try {
      const id = await doSave();
      toast(
        editingId
          ? "已保存。已排队/运行中的任务仍用原供应商配置，从下一次新建任务起生效。"
          : "已创建。将从下一次新建任务起生效。",
      );
      setEditingId(null);
      setForm(EMPTY_FORM);
      await load();
      if (testAfterSave) await doTest(id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const onDelete = async (p: ProviderPublic) => {
    await run(async () => {
      await api.deleteProvider(p.id);
    }, "已删除。");
    if (editingId === p.id) cancelEdit();
  };

  const applyPreset = (preset: { name: string; base_url: string }) => {
    setForm((f) => ({ ...f, name: preset.name, base_url: preset.base_url }));
    requestAnimationFrame(() => keyInputRef.current?.focus());
  };

  const renderConnStatus = (p: ProviderPublic) => {
    const entry = testResults[p.id];
    if (!entry) {
      return (
        <span className="conn-status idle">
          <span className="conn-dot" aria-hidden="true" />
          未测试
        </span>
      );
    }
    return (
      <span
        key={entry.ts}
        className={`conn-status ${entry.ok ? "ok" : "bad"}${entry.ok ? " conn-pop" : ""}`}
        role="status"
      >
        <span className="conn-dot" aria-hidden="true" />
        {entry.ok
          ? `连通正常 · ${entry.ms} ms`
          : `连接失败${entry.status != null ? ` · ${entry.status}` : ""}`}
      </span>
    );
  };

  return (
    <>
      <div className="page-head">
        <div className="overline">模型</div>
        <h1 className="page-title">供应商设置</h1>
        <p className="page-desc">
          Key 只保存在后端（<span className="mono">~/.auto-epub/providers.json</span>
          ），页面上只显示掩码。设为默认只影响之后新建的批次，已排队任务钉住的供应商不变。
        </p>
      </div>

      {error && <div className="error-box">{error}</div>}

      {providers.length === 0 && !error ? (
        <div className="card empty-state" style={{ marginBottom: "var(--s-6)" }}>
          <span className="empty-icon">
            <BookOpen size={48} strokeWidth={1.25} aria-hidden="true" />
          </span>
          <div className="empty-title">还没有供应商档案</div>
          <p className="empty-desc">
            先在下方表单里保存一个模型供应商（或点预设芯片快速填充），也可以导入已有的 .env 配置。
          </p>
          <button
            type="button"
            className="btn btn-secondary"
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
      ) : (
        providers.map((p) => (
          <section key={p.id} className="card provider-card" aria-label={`供应商 ${p.name}`}>
            <div className="provider-head">
              <ProviderAvatar name={p.name} />
              <span className="provider-name">{p.name}</span>
              {p.is_active && <span className="badge badge-default">默认</span>}
              {renderConnStatus(p)}
            </div>
            <div style={{ marginTop: "var(--s-3)" }}>
              <div className="provider-url">{p.base_url}</div>
              <div
                style={{
                  display: "flex",
                  gap: "var(--s-3)",
                  alignItems: "center",
                  flexWrap: "wrap",
                  marginTop: "var(--s-2)",
                }}
              >
                <span className="model-chip">{p.model}</span>
                <span className="masked-key" title="API Key 掩码（完整 Key 只保存在本机后端）">
                  {p.masked_key || "（无 Key）"}
                </span>
              </div>
              {testResults[p.id] && (
                <div
                  className="muted"
                  style={{
                    fontSize: 12.5,
                    marginTop: "var(--s-2)",
                    color: testResults[p.id].ok ? undefined : "var(--crimson)",
                  }}
                >
                  {testResults[p.id].message}
                </div>
              )}
            </div>
            <div className="actions" style={{ justifyContent: "flex-end", marginTop: "var(--s-4)", display: "flex" }}>
              {!p.is_active && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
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
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={busy || testingId === p.id}
                onClick={() => void doTest(p.id)}
              >
                {testingId === p.id ? (
                  <span className="btn-spinner" aria-hidden="true" />
                ) : (
                  <FlaskConical size={14} strokeWidth={1.5} aria-hidden="true" />
                )}
                测试连通性
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                disabled={busy}
                onClick={() => startEdit(p)}
              >
                <Pencil size={14} strokeWidth={1.5} aria-hidden="true" />
                编辑
              </button>
              <ConfirmPopover
                triggerLabel="删除"
                triggerClassName="btn btn-danger-ghost btn-sm"
                message={
                  p.is_active
                    ? `确定删除供应商「${p.name}」吗？它当前是默认供应商，删除后将无默认供应商。`
                    : `确定删除供应商「${p.name}」吗？`
                }
                confirmLabel="删除"
                busy={busy}
                disabled={busy}
                onConfirm={async () => {
                  await onDelete(p);
                }}
              />
            </div>
          </section>
        ))
      )}

      <h2 className="section-title" style={{ marginTop: "var(--s-8)" }}>
        {editingId ? "编辑供应商" : "新建供应商"}
      </h2>

      <div className="preset-chips" style={{ marginBottom: "var(--s-4)" }}>
        <span className="muted label">快速预设：</span>
        {PRESETS.map((preset) => (
          <button
            key={preset.name}
            type="button"
            className="chip"
            onClick={() => applyPreset(preset)}
            title={`填充 Base URL：${preset.base_url}`}
          >
            {preset.name}
          </button>
        ))}
      </div>

      <form
        ref={formRef}
        className="form-narrow"
        style={{ scrollMarginTop: 76 }}
        onSubmit={(e) => {
          e.preventDefault();
          void submitForm(false);
        }}
      >
        <div className="form-row-2">
          <div className="field">
            <label htmlFor="name">名称</label>
            <input
              id="name"
              className="input"
              type="text"
              required
              placeholder="如：StepFun / DeepSeek / 本地 Ollama"
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </div>
          <div className="field">
            <label htmlFor="model">模型名</label>
            <input
              id="model"
              className="input mono-input"
              type="text"
              required
              placeholder="如：step-3.5-flash"
              value={form.model}
              onChange={(e) => setForm({ ...form, model: e.target.value })}
            />
          </div>
        </div>
        <div className="field">
          <label htmlFor="base_url">Base URL（OpenAI 兼容）</label>
          <input
            id="base_url"
            className="input mono-input"
            type="url"
            required
            placeholder="https://api.example.com/v1"
            value={form.base_url}
            onChange={(e) => setForm({ ...form, base_url: e.target.value })}
          />
        </div>
        <div className="field">
          <label htmlFor="api_key">API Key{editingId ? "（留空表示不换）" : ""}</label>
          <div className="input-with-btn">
            <input
              ref={keyInputRef}
              id="api_key"
              className="input mono-input"
              type={showKey ? "text" : "password"}
              required={!editingId}
              autoComplete="off"
              placeholder={editingId ? "留空不换" : "sk-…"}
              value={form.api_key}
              onChange={(e) => setForm({ ...form, api_key: e.target.value })}
            />
            <button
              type="button"
              className="btn btn-ghost btn-icon eye-btn"
              aria-label={showKey ? "隐藏 API Key" : "显示 API Key"}
              aria-pressed={showKey}
              title={showKey ? "隐藏 API Key" : "显示 API Key"}
              onClick={() => setShowKey((v) => !v)}
            >
              {showKey ? (
                <EyeOff size={16} strokeWidth={1.5} aria-hidden="true" />
              ) : (
                <Eye size={16} strokeWidth={1.5} aria-hidden="true" />
              )}
            </button>
          </div>
        </div>
        <div className="actions">
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy && <span className="btn-spinner" aria-hidden="true" />}
            {editingId ? "保存修改" : "保存供应商"}
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={busy}
            onClick={() => void submitForm(true)}
          >
            {busy && <span className="btn-spinner" aria-hidden="true" />}
            测试并保存
          </button>
          {editingId && (
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={cancelEdit}>
              取消编辑
            </button>
          )}
        </div>
      </form>
    </>
  );
}
