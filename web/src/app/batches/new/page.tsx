"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { BookOpen, ChevronDown, X } from "lucide-react";

import { Cover } from "@/components/Cover";
import { Segmented } from "@/components/Segmented";
import { SwitchRow } from "@/components/Switch";
import { useToast } from "@/components/Toast";
import { api } from "@/lib/api";
import { parseBookName } from "@/lib/bookName";
import { formatBytes } from "@/lib/format";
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

const CONCURRENCY_HELP: Record<number, string> = {
  1: "完全串行，术语最一致，速度最慢。",
  2: "稳妥，适合被限流的免费额度。",
  3: "推荐。章节/块并行，术语一致性靠后续波次收敛。",
  4: "最快，更吃供应商额度，易触发限流。",
};

export default function NewBatchPage() {
  const router = useRouter();
  const toast = useToast();
  const inputRef = useRef<HTMLInputElement>(null);
  const [providers, setProviders] = useState<ProviderPublic[]>([]);
  const [providerId, setProviderId] = useState<string>("");
  const [files, setFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const [shake, setShake] = useState(false);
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
    const all = Array.from(incoming);
    const next = all.filter((f) => /\.epub$/i.test(f.name));
    if (next.length !== all.length) {
      // 非 .epub：Dropzone 抖动一次并 Toast（§7.2），不再整页报错
      toast("仅支持 .epub 文件，其余文件已忽略");
      setShake(true);
      window.setTimeout(() => setShake(false), 260);
    }
    if (next.length > 0) setFiles((prev) => [...prev, ...next]);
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
      await api.createBatch(form);
      toast("已加入队列");
      router.push("/");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const hasFiles = files.length > 0;

  return (
    <>
      <div className="page-head">
        <div className="overline">新建</div>
        <h1 className="page-title">新建批量翻译</h1>
        <p className="page-desc">
          支持一次上传多本书，按提交顺序排队；同一本书同一语言已有进行中任务时将拒绝重复提交。
        </p>
      </div>

      {error && <div className="error-box">{error}</div>}

      {providers.length === 0 && (
        <div className="warn-box">
          还没有模型供应商档案。请先到{" "}
          <Link href="/settings/providers" style={{ textDecoration: "underline" }}>
            供应商设置
          </Link>{" "}
          保存一个供应商档案，或一键导入现有的 <span className="mono">~/.auto-epub/.env</span>。
        </div>
      )}

      <div className="new-grid">
        <div>
          <div
            className={`dropzone${dragging ? " dragging" : ""}${hasFiles ? " compact" : ""}${shake ? " dz-shake" : ""}`}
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
            <span className="dz-icon" aria-hidden="true">
              <BookOpen size={hasFiles ? 24 : 48} strokeWidth={1.25} />
            </span>
            {hasFiles ? (
              <>
                <span style={{ flex: 1, minWidth: 0 }}>
                  <span className="label" style={{ color: "var(--ink-2)", display: "block" }}>
                    {dragging ? "松开即可添加" : "还可以继续添加 EPUB"}
                  </span>
                  <span className="muted" style={{ fontSize: 12.5 }}>
                    已选 {files.length} 本，拖拽或点击继续添加
                  </span>
                </span>
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => inputRef.current?.click()}>
                  选择文件
                </button>
              </>
            ) : (
              <>
                <div style={{ fontSize: 16, fontWeight: 600, color: "var(--ink)" }}>
                  {dragging ? "松开即可添加" : "把 EPUB 文件拖到这里"}
                </div>
                <div className="muted" style={{ fontSize: 13 }}>
                  或者点击选择，可以一次添加多本书
                </div>
                <button type="button" className="btn btn-secondary" onClick={() => inputRef.current?.click()}>
                  选择文件
                </button>
              </>
            )}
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

          {hasFiles && (
            <div className="file-list" aria-label="已选文件">
              {files.map((f, i) => {
                const parsed = parseBookName(f.name);
                return (
                  <div className="file-row" key={`${f.name}-${i}`}>
                    <Cover name={parsed.title} width={28} height={40} fontSize={9} />
                    <span className="file-title" title={f.name}>
                      {parsed.title}
                      {parsed.author ? ` · ${parsed.author}` : ""}
                    </span>
                    <span className="file-size">{formatBytes(f.size)}</span>
                    <button
                      type="button"
                      className="btn btn-ghost btn-icon"
                      aria-label={`移除 ${parsed.title}`}
                      onClick={() => setFiles((prev) => prev.filter((_, idx) => idx !== i))}
                    >
                      <X size={15} strokeWidth={1.5} />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <form
          className="card settings-panel"
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          <h2 className="section-title">翻译设置</h2>

          <div className="field">
            <label htmlFor="lang">目标语言</label>
            <div className="select-wrap">
              <select
                id="lang"
                className="select"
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
              <span className="select-chevron" aria-hidden="true">
                <ChevronDown size={16} strokeWidth={1.5} />
              </span>
            </div>
            {langPreset === "__custom__" && (
              <input
                type="text"
                className="input"
                style={{ marginTop: "var(--s-2)" }}
                placeholder="如：中文（简体）/ pt / ar"
                value={customLang}
                onChange={(e) => setCustomLang(e.target.value)}
                aria-label="自定义目标语言"
              />
            )}
          </div>

          <div className="field">
            <label htmlFor="provider">模型供应商</label>
            <div className="select-wrap">
              <select
                id="provider"
                className="select"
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
              <span className="select-chevron" aria-hidden="true">
                <ChevronDown size={16} strokeWidth={1.5} />
              </span>
            </div>
          </div>

          <div className="field">
            <span className="form-label" id="concurrency-label">
              并发数
            </span>
            <Segmented<string>
              ariaLabel="翻译并发数"
              value={String(concurrency)}
              onChange={(v) => setConcurrency(Number(v))}
              options={[
                { value: "1", label: "1" },
                { value: "2", label: "2" },
                { value: "3", label: "3", badge: "推荐" },
                { value: "4", label: "4" },
              ]}
            />
            <p className="help-text" aria-live="polite">
              {CONCURRENCY_HELP[concurrency]}
            </p>
          </div>

          <hr className="panel-divider" />

          <SwitchRow
            checked={translateToc}
            onChange={setTranslateToc}
            title="翻译目录"
            desc="目录条目标题译文化"
          />
          <SwitchRow
            checked={translateImages}
            onChange={setTranslateImages}
            title="翻译图片"
            desc="需支持视觉的模型"
          />
          <SwitchRow
            checked={resume}
            onChange={setResume}
            title="断点续传"
            desc="复用已校验的块缓存，跳过已完成部分"
          />

          <hr className="panel-divider" />

          <div className="submit-sticky">
            <button
              type="submit"
              className="btn btn-primary btn-block"
              disabled={busy || providers.length === 0 || files.length === 0}
            >
              {busy && <span className="btn-spinner" aria-hidden="true" />}
              {files.length === 0 ? "请先添加 EPUB" : `开始翻译 · ${files.length} 本`}
            </button>
          </div>
        </form>
      </div>
    </>
  );
}
