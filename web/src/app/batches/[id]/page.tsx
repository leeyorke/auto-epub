"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowDown, Ban, ChevronLeft, Copy, Download, FileText, RotateCcw, Trash2, X } from "lucide-react";

import { Cover } from "@/components/Cover";
import { ConfirmBubble, ConfirmPopover, DropdownMenu } from "@/components/Overlays";
import { ProgressBar, batchProgress, etaText, progressPercent } from "@/components/ProgressBar";
import { Segmented } from "@/components/Segmented";
import { StatusBadge, isActiveStatus, isTerminalStatus } from "@/components/StatusBadge";
import { useToast } from "@/components/Toast";
import { api } from "@/lib/api";
import { parseBookName } from "@/lib/bookName";
import { formatClock, formatDuration } from "@/lib/format";
import { useJobEvents } from "@/lib/useJobEvents";
import type { BatchPublic, JobEventPublic, JobPublic, JobStatus, LogTailPublic } from "@/lib/types";

/* ── 事件结构化（§9.2 控制台）：序号/事件名胶囊/键值对，raw 保留原文供复制 ── */

interface EventParts {
  kv: Array<{ k: string; v: string }>;
  raw: string;
  chapter: number | null;
}

function eventParts(evt: JobEventPublic): EventParts {
  const p = evt.payload;
  const kv: Array<{ k: string; v: string }> = [];
  const push = (k: string, value: unknown) => {
    if (value !== undefined && value !== null && value !== "") kv.push({ k, v: String(value) });
  };
  switch (evt.type) {
    case "job_started":
      push("总章数", p.total_chapters);
      push("待翻章", p.pending_chapters);
      push("待翻块", p.total_chunks);
      push("源语言", p.source_lang);
      break;
    case "chapter_started":
      push("章节", p.index);
      push("标题", p.title);
      push("位置", `${String(p.position ?? "")}/${String(p.pending_total ?? "")}`);
      break;
    case "chunk_started":
      push("章", p.chapter);
      push("块", `${String(p.chunk ?? "")}/${String(p.total_chunks ?? "")}`);
      push("尝试", `${String(p.attempt ?? "")} 次`);
      break;
    case "chunk_attempt":
      push("章", p.chapter);
      push("块", `${String(p.chunk ?? "")}/${String(p.total_chunks ?? "")}`);
      push("尝试", `${String(p.attempt ?? "")} 次`);
      push("状态", p.ok ? "通过" : "失败");
      if (p.cached) kv.push({ k: "缓存", v: "命中" });
      if (p.passthrough) kv.push({ k: "透传", v: "原样" });
      push("原因", p.reason);
      push("结束原因", p.finish_reason);
      break;
    case "chapter_done":
      push("章节", p.index);
      push("结果", p.ok ? "完成" : "未完成");
      push("通过块", `${String(p.passed_chunks ?? "")}/${String(p.total_chunks ?? "")}`);
      push("原因", p.reason);
      break;
    case "stage_started":
      push("阶段", p.stage === "toc" ? "目录" : p.stage === "images" ? "图片" : p.stage);
      break;
    case "job_done":
      push("完成", `${String(p.completed ?? "")}/${String(p.total ?? "")} 章`);
      break;
    case "job_failed":
      push("错误", p.message);
      break;
    case "job_cancelled":
      kv.push({ k: "状态", v: "已取消" });
      break;
    default:
      break;
  }
  const rawParts = [`#${evt.seq} ${evt.type}`, ...kv.map(({ k, v }) => `${k}=${v}`)];
  const chapterRaw = p.chapter ?? p.index;
  return {
    kv,
    raw: rawParts.join(" · "),
    chapter: typeof chapterRaw === "number" ? chapterRaw : null,
  };
}

type EventCategory = "ok" | "retry" | "bad" | null;

function eventCategory(evt: JobEventPublic): EventCategory {
  const p = evt.payload;
  switch (evt.type) {
    case "chunk_attempt":
      if (p.ok) return "ok";
      // 块最大尝试 3 次（MAX_CHUNK_RETRIES=2）：第 3 次仍失败即终局失败
      return typeof p.attempt === "number" && p.attempt >= 3 ? "bad" : "retry";
    case "chapter_done":
      return p.ok ? "ok" : "bad";
    case "job_done":
      return "ok";
    case "job_failed":
    case "job_cancelled":
      return "bad";
    default:
      return null;
  }
}

function eventNameClass(evt: JobEventPublic): string {
  const cat = eventCategory(evt);
  if (evt.type === "chunk_started") return "ev-info";
  if (evt.type === "chapter_done") return "ev-gilt";
  if (cat === "ok") return "ev-ok";
  if (cat === "retry") return "ev-gilt";
  if (cat === "bad") return "ev-err";
  return "";
}

function stageText(job: JobPublic, events: JobEventPublic[] = []): string {
  if (job.current_stage === "toc") return "翻译目录";
  if (job.current_stage === "images") return "翻译图片";
  if (job.current_stage === "done") return "已收尾";
  if (job.current_stage === "chapters" || job.current_chapter != null) {
    let attempt: unknown = null;
    for (let i = events.length - 1; i >= 0; i--) {
      const evt = events[i];
      if (
        evt.type === "chunk_started" &&
        evt.payload.chapter === job.current_chapter &&
        evt.payload.chunk === job.current_chunk
      ) {
        attempt = evt.payload.attempt;
        break;
      }
    }
    const where = [
      job.current_title ? `第 ${job.current_chapter} 章 ${job.current_title}` : `第 ${job.current_chapter} 章`,
      job.current_chunk != null && job.current_total_chunks != null
        ? `块 ${job.current_chunk + 1}/${job.current_total_chunks}`
        : null,
      attempt != null ? `第 ${String(attempt)} 次尝试` : null,
    ].filter(Boolean);
    return where.join(" · ") || "翻译正文";
  }
  return job.current_stage ?? "—";
}

/** 批次聚合状态（英雄区徽章）：有在跑的按运行中标，全完成才算完成。 */
function batchStatusOf(jobs: JobPublic[]): JobStatus {
  if (jobs.length === 0) return "queued";
  if (jobs.some((j) => j.status === "running" || j.status === "cancelling")) return "running";
  if (jobs.every((j) => j.status === "queued")) return "queued";
  if (jobs.some((j) => isActiveStatus(j.status))) return "queued";
  if (jobs.every((j) => j.status === "completed")) return "completed";
  if (jobs.every((j) => j.status === "completed" || j.status === "completed_with_failures")) {
    return "completed_with_failures";
  }
  if (jobs.every((j) => j.status === "failed" || j.status === "interrupted")) return "failed";
  if (jobs.some((j) => j.status === "completed" || j.status === "completed_with_failures")) {
    return "completed_with_failures";
  }
  return jobs.find((j) => !isActiveStatus(j.status))?.status ?? "queued";
}

/** 英雄区百分比 300ms 数字插值（§10）：rAF 从当前显示值平滑追(target)。 */
function useAnimatedPercent(target: number): number {
  const [display, setDisplay] = useState(target);
  const displayRef = useRef(target);
  const rafRef = useRef<number | null>(null);

  useEffect(() => {
    const from = displayRef.current;
    if (from === target) return;
    const startedAt = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - startedAt) / 300);
      const eased = 1 - Math.pow(1 - t, 3);
      const value = Math.round(from + (target - from) * eased);
      displayRef.current = value;
      setDisplay(value);
      if (t < 1) rafRef.current = requestAnimationFrame(tick);
    };
    rafRef.current = requestAnimationFrame(tick);
    return () => {
      if (rafRef.current != null) cancelAnimationFrame(rafRef.current);
    };
  }, [target]);

  return display;
}

/* ── 章节矩阵（§9.2）：状态全部由事件流推导，不新增后端接口 ── */

type ChapterCellState = "wait" | "running" | "done" | "failed";

interface ChapterCell {
  state: ChapterCellState;
  passed: number;
  total: number | null;
}

function buildChapterCells(job: JobPublic, events: JobEventPublic[]): ChapterCell[] {
  const byChapter = new Map<number, ChapterCell>();
  const passedChunks = new Map<number, Set<number>>();
  const ensure = (idx: number): ChapterCell => {
    let cell = byChapter.get(idx);
    if (!cell) {
      cell = { state: "wait", passed: 0, total: null };
      byChapter.set(idx, cell);
    }
    return cell;
  };

  for (const evt of events) {
    const p = evt.payload;
    if (evt.type === "chapter_done" && typeof p.index === "number") {
      const cell = ensure(p.index);
      cell.state = p.ok ? "done" : "failed";
      if (typeof p.total_chunks === "number") cell.total = p.total_chunks;
      if (typeof p.passed_chunks === "number") cell.passed = p.passed_chunks;
    } else if (evt.type === "chunk_started" && typeof p.chapter === "number") {
      const cell = ensure(p.chapter);
      if (cell.state === "wait") cell.state = "running";
      if (typeof p.total_chunks === "number") cell.total = p.total_chunks;
    } else if (evt.type === "chunk_attempt" && typeof p.chapter === "number") {
      const cell = ensure(p.chapter);
      if (typeof p.total_chunks === "number" && cell.total == null) cell.total = p.total_chunks;
      if (p.ok && typeof p.chunk === "number") {
        const set = passedChunks.get(p.chapter) ?? new Set<number>();
        set.add(p.chunk);
        passedChunks.set(p.chapter, set);
        if (cell.state !== "done" && cell.state !== "failed") cell.passed = set.size;
        if (cell.state === "wait") cell.state = "running";
      }
    }
  }

  if (job.current_chapter != null) {
    const cell = ensure(job.current_chapter);
    if (cell.state === "wait") cell.state = "running";
    if (job.current_total_chunks != null && cell.total == null) cell.total = job.current_total_chunks;
  }

  const cells: ChapterCell[] = [];
  for (let n = 1; n <= job.total_chapters; n++) {
    cells.push(byChapter.get(n) ?? { state: "wait", passed: 0, total: null });
  }
  return cells;
}

function ChapterMatrix({
  job,
  events,
  filterChapter,
  onSelectChapter,
}: {
  job: JobPublic;
  events: JobEventPublic[];
  filterChapter: number | null;
  onSelectChapter: (chapter: number | null) => void;
}) {
  const cells = useMemo(() => buildChapterCells(job, events), [job, events]);
  const prevStates = useRef<ChapterCellState[]>([]);
  const [popped, setPopped] = useState<Set<number>>(new Set());

  // 方块变为完成时点亮一次（scale 回弹）——仅状态真正变化的那一格
  useEffect(() => {
    const prev = prevStates.current;
    const newly = cells
      .map((c, i) => (c.state === "done" && prev[i] != null && prev[i] !== "done" ? i + 1 : null))
      .filter((n): n is number => n != null);
    prevStates.current = cells.map((c) => c.state);
    if (newly.length === 0) return;
    setPopped((s) => new Set([...s, ...newly]));
    const t = setTimeout(() => {
      setPopped((s) => {
        const next = new Set(s);
        newly.forEach((n) => next.delete(n));
        return next;
      });
    }, 200);
    return () => clearTimeout(t);
  }, [cells]);

  const stateLabel = (s: ChapterCellState) =>
    s === "done" ? "已完成" : s === "running" ? "进行中" : s === "failed" ? "失败" : "等待中";

  return (
    <section aria-label="章节矩阵">
      <div className="matrix-head">
        <h2 className="section-title" style={{ marginBottom: 0 }}>
          章节矩阵
        </h2>
        <span className="muted label">点击方块按章过滤事件流</span>
        <span className="matrix-legend" aria-hidden="true">
          <span className="legend-item">
            <span className="legend-swatch" style={{ background: "var(--jade)" }} /> 完成
          </span>
          <span className="legend-item">
            <span className="legend-swatch" style={{ background: "var(--gilt-1)" }} /> 进行
          </span>
          <span className="legend-item">
            <span className="legend-swatch" style={{ background: "var(--well)", border: "1px solid var(--line)" }} /> 等待
          </span>
          <span className="legend-item">
            <span className="legend-swatch" style={{ background: "var(--crimson)" }} /> 失败
          </span>
        </span>
      </div>
      <div className="matrix">
        {cells.map((cell, i) => {
          const n = i + 1;
          const tip = `第 ${n} 章 · ${cell.total != null ? `${cell.passed}/${cell.total} 块` : "块数未知"} · ${stateLabel(cell.state)}`;
          return (
            <button
              key={n}
              type="button"
              className={`matrix-cell${cell.state === "done" ? " is-done" : ""}${cell.state === "running" ? " is-running" : ""}${cell.state === "failed" ? " is-failed" : ""}${popped.has(n) ? " cell-pop" : ""}${filterChapter === n ? " cell-active" : ""}`}
              title={tip}
              aria-label={`${tip}（点击过滤事件流）`}
              aria-pressed={filterChapter === n}
              onClick={() => onSelectChapter(filterChapter === n ? null : n)}
            />
          );
        })}
      </div>
    </section>
  );
}

/* ── 实时事件流控制台（§9.2）── */

type LogFilter = "all" | "ok" | "retry" | "bad";

function EventConsole({
  events,
  connPill,
  filterChapter,
  onClearChapterFilter,
  consoleRef,
}: {
  events: JobEventPublic[];
  connPill: React.ReactNode;
  filterChapter: number | null;
  onClearChapterFilter: () => void;
  consoleRef: React.RefObject<HTMLDivElement | null>;
}) {
  const toast = useToast();
  const [filter, setFilter] = useState<LogFilter>("all");
  const [autoScroll, setAutoScroll] = useState(true);
  const [stick, setStick] = useState(true);

  const rows = useMemo(() => {
    return events
      .map((evt) => ({ evt, parts: eventParts(evt), cat: eventCategory(evt) }))
      .filter(({ evt, parts, cat }) => {
        if (filterChapter != null && parts.chapter !== filterChapter) return false;
        if (filter === "all") return true;
        return cat === filter;
      });
  }, [events, filter, filterChapter]);

  useEffect(() => {
    const el = consoleRef.current;
    if (el && stick && autoScroll) el.scrollTop = el.scrollHeight;
  }, [rows.length, stick, autoScroll, consoleRef]);

  const onScroll = () => {
    const el = consoleRef.current;
    if (!el) return;
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
    setStick(nearBottom);
  };

  const copyRows = async () => {
    try {
      await navigator.clipboard.writeText(rows.map((r) => r.parts.raw).join("\n"));
      toast(`已复制 ${rows.length} 行事件日志`);
    } catch {
      toast("复制失败，请手动选中文本复制");
    }
  };

  return (
    <div className="console">
      <div className="console-bar">
        <span className="console-title">实时事件流</span>
        {connPill}
        {filterChapter != null && (
          <button
            type="button"
            className="conn-pill"
            onClick={onClearChapterFilter}
            title="清除章节过滤"
            aria-label={`正在按第 ${filterChapter} 章过滤，点击清除`}
          >
            章={filterChapter}
            <X size={12} strokeWidth={1.5} aria-hidden="true" />
          </button>
        )}
        <span style={{ flex: 1 }} />
        <Segmented<LogFilter>
          className="console-seg"
          ariaLabel="按事件类别过滤"
          value={filter}
          onChange={setFilter}
          options={[
            { value: "all", label: "全部" },
            { value: "ok", label: "成功" },
            { value: "retry", label: "重试" },
            { value: "bad", label: "失败" },
          ]}
        />
        <span className="actions">
          <button
            type="button"
            role="switch"
            aria-checked={autoScroll}
            aria-label="自动滚动"
            className="switch"
            onClick={() => setAutoScroll((v) => !v)}
          >
            <span className="switch-knob" aria-hidden="true" />
          </button>
          <span style={{ color: "var(--console-dim)", fontSize: 12.5 }}>自动滚动</span>
        </span>
        <button
          type="button"
          className="btn btn-ghost btn-icon console-btn"
          onClick={() => void copyRows()}
          aria-label="复制事件日志"
          title="复制事件日志"
        >
          <Copy size={15} strokeWidth={1.5} />
        </button>
      </div>
      <div className="console-wrap">
        <div
          ref={consoleRef}
          className="console-body"
          role="log"
          aria-label="实时事件流日志"
          tabIndex={0}
          onScroll={onScroll}
        >
          {rows.length === 0 ? (
            <div className="log-empty">暂无符合条件的事件</div>
          ) : (
            rows.map(({ evt, parts }) => (
              <div key={evt.seq} className="log-row">
                <span className="log-seq">#{evt.seq}</span>
                <span className={`log-name ${eventNameClass(evt)}`}>{evt.type}</span>
                <span className="log-kv">
                  {parts.kv.map(({ k, v }, i) => (
                    <span key={i}>
                      {i > 0 && <span className="sep">·</span>}
                      <span className="k">{k}=</span>
                      <span className="v">{v}</span>
                    </span>
                  ))}
                </span>
              </div>
            ))
          )}
        </div>
        {!stick && (
          <button
            type="button"
            className="btn btn-primary btn-sm to-latest"
            onClick={() => {
              setStick(true);
              const el = consoleRef.current;
              if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
            }}
          >
            <ArrowDown size={13} strokeWidth={1.5} aria-hidden="true" />
            回到最新
          </button>
        )}
      </div>
    </div>
  );
}

/* ── 紧凑书行（多本书批次，§9.2）── */

function BookRow({
  job,
  selected,
  events,
  onSelect,
  onChanged,
}: {
  job: JobPublic;
  selected: boolean;
  events: JobEventPublic[];
  onSelect: () => void;
  onChanged: () => void;
}) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<"cancel" | "clear" | null>(null);
  const parsed = parseBookName(job.display_name);

  const run = async (fn: (id: string) => Promise<unknown>, okMessage: string) => {
    setBusy(true);
    try {
      await fn(job.id);
      toast(okMessage);
      onChanged();
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className={`card card-interactive book-row${selected ? " selected" : ""}`}
      role="button"
      tabIndex={0}
      aria-pressed={selected}
      aria-label={`查看《${parsed.title}》的进度与日志`}
      title={job.display_name}
      onClick={onSelect}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onSelect();
        }
      }}
    >
      <Cover name={parsed.title} width={36} height={50} fontSize={11} />
      <span className="book-row-main">
        <span className="book-row-title-sm" style={{ display: "block" }}>
          {parsed.title}
        </span>
        <span className="muted" style={{ fontSize: 12.5 }}>
          {stageText(job, selected ? events : [])}
          {etaText(job) ? ` · ${etaText(job)}` : ""}
        </span>
      </span>
      <StatusBadge status={job.status} />
      <ProgressBar
        completed={job.completed_chapters}
        total={job.total_chapters}
        completedChunks={job.completed_chunks}
        totalChunks={job.total_chunks}
        status={job.status}
      />
      <span className="actions" onClick={(e) => e.stopPropagation()}>
        {job.has_output && (
          <a
            className="btn btn-primary btn-sm btn-icon"
            href={api.downloadUrl(job.id)}
            title={`下载译本（${job.output_file ?? job.display_name}）`}
            aria-label={`下载《${parsed.title}》译本`}
          >
            <Download size={15} strokeWidth={1.5} aria-hidden="true" />
          </a>
        )}
        <span className="pop-wrap">
          <DropdownMenu
            ariaLabel={`《${parsed.title}》更多操作`}
            disabled={busy}
            items={[
              ...(isTerminalStatus(job.status)
                ? [
                    {
                      label: "续译",
                      icon: <RotateCcw size={14} strokeWidth={1.5} />,
                      disabled: busy,
                      onClick: () => void run((id) => api.retryJob(id), "已加入续译队列"),
                    },
                  ]
                : []),
              ...(isActiveStatus(job.status)
                ? [
                    {
                      label: "取消翻译",
                      icon: <Ban size={14} strokeWidth={1.5} />,
                      danger: true,
                      disabled: busy,
                      onClick: () => setConfirm("cancel"),
                    },
                  ]
                : []),
              {
                label: "清除缓存",
                icon: <Trash2 size={14} strokeWidth={1.5} />,
                disabled: busy || isActiveStatus(job.status),
                onClick: () => setConfirm("clear"),
              },
            ]}
          />
          {confirm === "cancel" && (
            <ConfirmBubble
              message={`确定取消翻译《${parsed.title}》？已完成的块会保留在缓存中，可随时续译。`}
              confirmLabel="取消翻译"
              busy={busy}
              onClose={() => setConfirm(null)}
              onConfirm={async () => {
                await run((id) => api.cancelJob(id), "已请求取消翻译");
              }}
            />
          )}
          {confirm === "clear" && (
            <ConfirmBubble
              message={`确定清除《${parsed.title}》的翻译缓存吗？下次翻译将从头开始。`}
              confirmLabel="清除缓存"
              busy={busy}
              onClose={() => setConfirm(null)}
              onConfirm={async () => {
                await run((id) => api.clearJobCache(id), "已清除翻译缓存");
              }}
            />
          )}
        </span>
      </span>
    </div>
  );
}

/* ── 页面 ── */

export default function BatchDetailPage() {
  const params = useParams<{ id: string }>();
  const batchId = params.id;
  const toast = useToast();
  const [batch, setBatch] = useState<BatchPublic | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [log, setLog] = useState<LogTailPublic | null>(null);
  const [logOpen, setLogOpen] = useState(false);
  const [busyJob, setBusyJob] = useState<string | null>(null);
  const [filterChapter, setFilterChapter] = useState<number | null>(null);
  const consoleBodyRef = useRef<HTMLDivElement>(null);
  const consoleSectionRef = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    try {
      const data = await api.getBatch(batchId);
      setBatch(data);
      setError(null);
      setSelectedJobId((prev) => {
        if (prev && data.jobs.some((j) => j.id === prev)) return prev;
        return data.jobs[0]?.id ?? null;
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [batchId]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 3000);
    return () => clearInterval(timer);
  }, [load]);

  const selectedJob = useMemo(
    () => batch?.jobs.find((j) => j.id === selectedJobId) ?? null,
    [batch, selectedJobId],
  );

  const { events, sseConnected, polling, closed, lastDataAt } = useJobEvents(
    selectedJobId,
    selectedJobId != null,
  );

  useEffect(() => {
    if (!selectedJobId) {
      setLog(null);
      return;
    }
    let cancelled = false;
    const fetchLog = async () => {
      try {
        const data = await api.jobLog(selectedJobId, 200);
        if (!cancelled) setLog(data);
      } catch {
        // 日志拉取失败不打断详情页（正文阶段日志可能还没生成）
      }
    };
    void fetchLog();
    const timer = setInterval(() => void fetchLog(), 5000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [selectedJobId]);

  // 切换书籍时清掉章节过滤（旧章节号对新书无意义）
  useEffect(() => {
    setFilterChapter(null);
  }, [selectedJobId]);

  const act = async (job: JobPublic, fn: (id: string) => Promise<unknown>, okMessage: string) => {
    setBusyJob(job.id);
    try {
      await fn(job.id);
      toast(okMessage);
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyJob(null);
    }
  };

  const headerProgress = batchProgress(batch?.jobs ?? []);
  const heroPct = progressPercent(headerProgress.completed, headerProgress.total);
  const animatedPct = useAnimatedPercent(heroPct);
  const batchStatus = batchStatusOf(batch?.jobs ?? []);

  // 完成盖章（§9.2）：仅当本页存活期间状态变为「已完成」时播放落地动画；
  // 刷新后直接看已完成批次则静态显示（prevRef 初值即当前状态，跳过首次）。
  const prevBatchStatus = useRef<JobStatus | null>(null);
  const [stampAnim, setStampAnim] = useState(false);
  useEffect(() => {
    const prev = prevBatchStatus.current;
    if (prev != null && prev !== "completed" && batchStatus === "completed") {
      setStampAnim(true);
    }
    prevBatchStatus.current = batchStatus;
  }, [batchStatus]);

  const onSelectChapter = (chapter: number | null) => {
    setFilterChapter(chapter);
    if (chapter != null) {
      consoleSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  };

  const copyLogPath = async (path: string) => {
    try {
      await navigator.clipboard.writeText(path);
      toast("已复制日志路径");
    } catch {
      toast("复制失败，请手动选中路径复制");
    }
  };

  if (error && !batch) {
    return (
      <>
        <Link href="/" className="back-link">
          <ChevronLeft size={15} strokeWidth={1.5} aria-hidden="true" />
          返回任务列表
        </Link>
        <h1 className="page-title">批次详情</h1>
        <div className="error-box">{error}</div>
      </>
    );
  }
  if (!batch) return <p className="muted">加载中…</p>;

  const firstJob = batch.jobs[0];
  const firstParsed = firstJob ? parseBookName(firstJob.display_name) : null;
  const selectedParsed = selectedJob ? parseBookName(selectedJob.display_name) : null;
  const isBatchDone = batchStatus === "completed";

  const sumChunksDone = batch.jobs.reduce((s, j) => s + j.completed_chunks, 0);
  const sumChunksTotal = batch.jobs.reduce((s, j) => s + j.total_chunks, 0);
  const sumChaptersDone = batch.jobs.reduce((s, j) => s + j.completed_chapters, 0);
  const sumChaptersTotal = batch.jobs.reduce((s, j) => s + j.total_chapters, 0);
  const startedTimes = batch.jobs
    .map((j) => (j.started_at ? new Date(j.started_at).getTime() : NaN))
    .filter((n) => !Number.isNaN(n));
  const finishedTimes = batch.jobs
    .map((j) => (j.finished_at ? new Date(j.finished_at).getTime() : NaN))
    .filter((n) => !Number.isNaN(n));
  const heroDuration =
    startedTimes.length > 0
      ? formatDuration((finishedTimes.length > 0 ? Math.max(...finishedTimes) : Date.now()) - Math.min(...startedTimes))
      : "—";

  const connPill = closed ? (
    <span className="conn-pill" aria-live="polite">
      事件流已关闭
      {lastDataAt ? (
        <>
          {" · 最近更新 "}
          <span className="mono">{formatClock(lastDataAt)}</span>
        </>
      ) : null}
    </span>
  ) : sseConnected ? (
    <span className="conn-pill live" aria-live="polite">
      <span className="dot-live" aria-hidden="true" />
      已连接
    </span>
  ) : polling ? (
    <span className="conn-pill" aria-live="polite">
      轮询兜底中
    </span>
  ) : (
    <span className="conn-pill" aria-live="polite">
      正在重试…
    </span>
  );

  const logBasename = log?.log_file ? log.log_file.split(/[\\/]/).pop() ?? log.log_file : null;

  return (
    <>
      <Link href="/" className="back-link">
        <ChevronLeft size={15} strokeWidth={1.5} aria-hidden="true" />
        返回任务列表
      </Link>

      <div className="page-head" style={{ marginBottom: "var(--s-6)" }}>
        <div className="overline">批次详情</div>
        <h1 className="page-title" title={firstJob?.display_name ?? undefined}>
          {firstParsed?.title ?? "批次详情"}
          <StatusBadge status={batchStatus} />
        </h1>
        <p className="page-desc">
          创建于 {new Date(batch.created_at).toLocaleString()} · 目标语言{" "}
          <span className="mono">{batch.target_lang}</span> · {batch.provider_name ?? "—"}
          {batch.provider_model && (
            <>
              （<span className="mono">{batch.provider_model}</span>）
            </>
          )}{" "}
          · 共 {batch.jobs.length} 本
        </p>
        <p className="page-desc" style={{ marginTop: "var(--s-1)" }}>
          {headerProgress.note
            ? `${headerProgress.note}。`
            : "批次进度（按各书块数加权）。"}
          关闭页面不会中断翻译。
        </p>
      </div>

      {error && <div className="error-box">{error}</div>}

      <section className="card hero" aria-label="批次总进度">
        {isBatchDone && (
          <span className={`seal-stamp${stampAnim ? " seal-anim" : ""}`} aria-hidden="true">
            译
          </span>
        )}
        <div className="hero-main">
          {firstJob && <Cover name={firstParsed?.title ?? firstJob.display_name} width={72} height={102} fontSize={17} />}
          <div className="hero-pct-wrap">
            <div className="hero-pct" aria-label={`批次进度 ${heroPct}%`}>
              {animatedPct}
              <span style={{ fontSize: 28 }}>%</span>
            </div>
            <ProgressBar
              hero
              completed={headerProgress.completed}
              total={headerProgress.total}
              completedChunks={headerProgress.unit === "chunk" ? headerProgress.completed : undefined}
              totalChunks={headerProgress.unit === "chunk" ? headerProgress.total : undefined}
              status={batchStatus}
            />
            <div className="actions" style={{ marginTop: "var(--s-5)" }}>
              {selectedJob?.has_output && (
                <a
                  className="btn btn-primary"
                  href={api.downloadUrl(selectedJob.id)}
                  title={`下载译本（${selectedJob.output_file ?? selectedJob.display_name}）`}
                >
                  <Download size={15} strokeWidth={1.5} aria-hidden="true" />
                  下载译本 · {batch.target_lang}.epub
                </a>
              )}
              {selectedJob && isTerminalStatus(selectedJob.status) && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={busyJob === selectedJob.id}
                  onClick={() =>
                    void act(selectedJob, (id) => api.retryJob(id), "已加入续译队列")
                  }
                >
                  {busyJob === selectedJob.id && <span className="btn-spinner" aria-hidden="true" />}
                  <RotateCcw size={15} strokeWidth={1.5} aria-hidden="true" />
                  续译
                </button>
              )}
              {selectedJob && isActiveStatus(selectedJob.status) && (
                <ConfirmPopover
                  triggerLabel="取消翻译"
                  trigger={
                    <>
                      <Ban size={15} strokeWidth={1.5} aria-hidden="true" />
                      取消翻译
                    </>
                  }
                  triggerClassName="btn btn-danger-ghost"
                  message={`确定取消翻译《${selectedParsed?.title ?? selectedJob.display_name}》？已完成的块会保留在缓存中，可随时续译。`}
                  confirmLabel="取消翻译"
                  busy={busyJob === selectedJob.id}
                  disabled={busyJob === selectedJob.id}
                  onConfirm={async () => {
                    await act(selectedJob, (id) => api.cancelJob(id), "已请求取消翻译");
                  }}
                />
              )}
              {selectedJob && !isActiveStatus(selectedJob.status) && (
                <ConfirmPopover
                  triggerLabel="清除缓存"
                  triggerClassName="btn btn-ghost"
                  message={`确定清除《${selectedParsed?.title ?? selectedJob.display_name}》的翻译缓存吗？下次翻译将从头开始。`}
                  confirmLabel="清除缓存"
                  busy={busyJob === selectedJob.id}
                  disabled={busyJob === selectedJob.id}
                  onConfirm={async () => {
                    await act(selectedJob, (id) => api.clearJobCache(id), "已清除翻译缓存");
                  }}
                />
              )}
            </div>
          </div>
        </div>
        <div className="hero-stats">
          <div className="hero-stat">
            <div className="hero-stat-label">块</div>
            <div className="hero-stat-value">
              {sumChunksDone} / {sumChunksTotal}
            </div>
          </div>
          <div className="hero-stat">
            <div className="hero-stat-label">章节</div>
            <div className="hero-stat-value">
              {sumChaptersDone} / {sumChaptersTotal}
            </div>
          </div>
          <div className="hero-stat">
            <div className="hero-stat-label">并发</div>
            <div className="hero-stat-value">{batch.concurrency}</div>
          </div>
          <div className="hero-stat">
            <div className="hero-stat-label">用时</div>
            <div className="hero-stat-value">{heroDuration}</div>
          </div>
          <div className="hero-stat">
            <div className="hero-stat-label">供应商</div>
            <div className="hero-stat-value" style={{ fontFamily: "var(--font-ui)", fontSize: 14 }}>
              {batch.provider_name ?? "—"}
            </div>
          </div>
        </div>
      </section>

      {batch.jobs.length > 1 && (
        <div className="book-rows">
          {batch.jobs.map((job) => (
            <BookRow
              key={job.id}
              job={job}
              selected={job.id === selectedJobId}
              events={events}
              onSelect={() => setSelectedJobId(job.id)}
              onChanged={() => void load()}
            />
          ))}
        </div>
      )}

      {selectedJob && selectedJob.failed_chapters.length > 0 && (
        <div className="warn-box">
          失败/未完成章节：{selectedJob.failed_chapters.join("、")}（可点「续译」继续补齐）
        </div>
      )}
      {selectedJob?.status === "completed_with_failures" && (
        <div className="warn-box">
          译本已生成，但未完成章节仍是原文或译文不完整；可点「续译」继续补齐。
        </div>
      )}
      {selectedJob?.error && <div className="error-box">错误：{selectedJob.error}</div>}

      {selectedJob && selectedJob.total_chapters > 0 && (
        <ChapterMatrix
          job={selectedJob}
          events={events}
          filterChapter={filterChapter}
          onSelectChapter={onSelectChapter}
        />
      )}

      <div ref={consoleSectionRef} style={{ scrollMarginTop: 76 }}>
        <EventConsole
          events={events}
          connPill={connPill}
          filterChapter={filterChapter}
          onClearChapterFilter={() => setFilterChapter(null)}
          consoleRef={consoleBodyRef}
        />
      </div>

      <div style={{ marginBottom: "var(--s-8)" }}>
        <button
          type="button"
          className="logtail-bar"
          style={logOpen ? { marginBottom: "var(--s-2)" } : undefined}
          aria-expanded={logOpen}
          onClick={() => setLogOpen((v) => !v)}
        >
          <FileText size={15} strokeWidth={1.5} aria-hidden="true" />
          <span style={{ fontWeight: 500 }}>诊断日志尾巴</span>
          <span className="logtail-name">{logBasename ?? "暂无日志文件"}</span>
          {log?.log_file && (
            <span
              role="button"
              tabIndex={0}
              className="btn btn-ghost btn-sm"
              onClick={(e) => {
                e.stopPropagation();
                void copyLogPath(log.log_file as string);
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.stopPropagation();
                  void copyLogPath(log.log_file as string);
                }
              }}
            >
              <Copy size={13} strokeWidth={1.5} aria-hidden="true" />
              复制路径
            </span>
          )}
        </button>
        {logOpen && (
          <div className="console" style={{ marginBottom: 0 }}>
            <div className="console-body plain" role="log" aria-label="诊断日志尾巴">
              {log && log.lines.length > 0
                ? log.lines.join("\n")
                : "暂无日志（任务开始翻译后这里会出现每块每次尝试的记录）"}
            </div>
          </div>
        )}
      </div>
    </>
  );
}
