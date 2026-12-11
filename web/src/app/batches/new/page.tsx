"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { api } from "@/lib/api";
import type { ProviderPublic } from "@/lib/types";

const LANG_PRESETS = [
  { value: "zh", label: "中文 (zh)" },
  { value: "en", label: "英文 (en)" },
  { value: "ja", label: "日文 (ja)" },
  { value: "ko", label: "韩文 (ko)" },
  { value: "fr", label: "法文 (fr)" },
  { value: "de", label: "德文 (de)" },
  { value: "es", label: "西班牙文 (es)" },
  { value: "ru", label: "俄文 (ru)" },
];

export default function NewBatchPage() {
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const [providers, setProviders] = useState<ProviderPublic[]>([]);
  const [providerId, setProviderId] = useState<string>("");
  const [files, setFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const [langPreset, setLangPreset] = useState("zh");
  const [customLang, setCustomLang] = useState("");
  const [translateToc, setTranslateToc] = useState(true);
  const [translateImages, setTranslateImages] = useState(false);
  const [resume, setResume] = useState(true);
  const [concurrency, setConcurrency] = useState(3);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadProviders = useCallback(async () => {
    try {
      const data = await api.listProviders();
      setProviders(data.providers);
      const active = data.providers.find((p) => p.is_active) ?? data.providers[0];
      if (active) setProviderId(active.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void loadProviders();
  }, [loadProviders]);

  const addFiles = (incoming: FileList | File[] | null) => {
    if (!incoming) return;
    const next = Array.from(incoming).filter((f) => /\.epub$/i.test(f.name));
    if (next.length !== Array.from(incoming).length) {
      setError("仅支持 .epub 文件，其余文件已忽略");
    }
    setFiles((prev) => [...prev, ...next]);
  };

  const targetLang = (langPreset === "__custom__" ? customLang : langPreset).trim();

  const submit = async () => {
    setError(null);
    if (files.length === 0) {
      setError("请至少选择一个 EPUB 文件");
      return;
    }
    if (!targetLang) {
      setError("目标语言不能为空");
      return;
    }
    if (!providerId) {
      setError("尚未配置模型供应商，请先在设置页添加");
      return;
    }
    const form = new FormData();
    for (const f of files) form.append("files", f);
    form.append("target_lang", targetLang);
    form.append("provider_id", providerId);
    form.append("translate_toc", String(translateToc));
    form.append("translate_images", String(translateImages));
    form.append("resume", String(resume));
    form.append("concurrency", String(concurrency));

    setBusy(true);
    try {
      const batch = await api.createBatch(form);
      router.push(`/batches/${batch.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <h1>新建批量翻译</h1>
      <p className="muted">
        支持一次上传多本书，按提交顺序排队翻译；同一本书同一语言已有进行中的任务时将拒绝重复提交。
      </p>
      {error && <div className="error-box">{error}</div>}

      {providers.length === 0 ? (
        <div className="warn-box">
          还没有模型供应商档案。请先到{" "}
          <Link href="/settings/providers">供应商设置</Link>{" "}
          新建档案，或一键导入现有的 <code>~/.auto-epub/.env</code>。
        </div>
      ) : null}

      <div
        className={`dropzone${dragging ? " dragging" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          addFiles(e.dataTransfer.files);
        }}
      >
        把 EPUB 文件拖进来，或{" "}
        <button type="button" onClick={() => inputRef.current?.click()}>
          选择文件
        </button>
        <input
          ref={inputRef}
          type="file"
          accept=".epub"
          multiple
          hidden
          onChange={(e) => {
            addFiles(e.target.files);
            e.target.value = "";
          }}
        />
      </div>

      {files.length > 0 && (
        <>
          <p>待翻译（{files.length} 本）：</p>
          <ul className="file-list">
            {files.map((f, i) => (
              <li key={`${f.name}-${i}`}>
                {f.name}（约 {(f.size / 1024 / 1024).toFixed(1)} MB）{" "}
                <button
                  type="button"
                  onClick={() => setFiles((prev) => prev.filter((_, idx) => idx !== i))}
                >
                  移除
                </button>
              </li>
            ))}
          </ul>
        </>
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <div className="field">
          <label htmlFor="lang">目标语言</label>
          <select
            id="lang"
            value={langPreset}
            onChange={(e) => setLangPreset(e.target.value)}
          >
            {LANG_PRESETS.map((l) => (
              <option key={l.value} value={l.value}>
                {l.label}
              </option>
            ))}
            <option value="__custom__">自定义…</option>
          </select>
          {langPreset === "__custom__" && (
            <input
              type="text"
              style={{ marginTop: "0.5rem" }}
              placeholder="如：中文（简体）/ pt / ar"
              value={customLang}
              onChange={(e) => setCustomLang(e.target.value)}
            />
          )}
        </div>

        <div className="field">
          <label htmlFor="provider">模型供应商</label>
          <select
            id="provider"
            value={providerId}
            onChange={(e) => setProviderId(e.target.value)}
          >
            {providers.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} · {p.model}
                {p.is_active ? "（默认）" : ""}
              </option>
            ))}
          </select>
        </div>

        <div className="field">
          <label htmlFor="concurrency">并发数</label>
          <select
            id="concurrency"
            value={concurrency}
            onChange={(e) => setConcurrency(Number(e.target.value))}
          >
            <option value={1}>串行（1，完全一致的旧行为）</option>
            <option value={2}>2</option>
            <option value={3}>3（推荐）</option>
            <option value={5}>5</option>
          </select>
          <p className="muted" style={{ marginTop: "0.35rem" }}>
            越高越快、越吃供应商额度；频繁被限流时调回 1 或 2。并发时章节/块并行
            翻译，术语一致性靠后波次收敛；要完全一致请选串行 1。
          </p>
        </div>

        <div className="checkbox-row">
          <label>
            <input
              type="checkbox"
              checked={translateToc}
              onChange={(e) => setTranslateToc(e.target.checked)}
            />
            翻译目录
          </label>
          <label>
            <input
              type="checkbox"
              checked={translateImages}
              onChange={(e) => setTranslateImages(e.target.checked)}
            />
            翻译图片（需支持视觉的模型）
          </label>
          <label>
            <input type="checkbox" checked={resume} onChange={(e) => setResume(e.target.checked)} />
            断点续传（复用已校验块）
          </label>
        </div>

        <button type="submit" className="primary" disabled={busy || providers.length === 0}>
          {busy ? "提交中…" : `开始翻译（${files.length} 本）`}
        </button>
      </form>
    </>
  );
}
