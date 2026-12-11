"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";

import { ProgressBar, batchProgress, etaText } from "@/components/ProgressBar";
import { StatusBadge, isActiveStatus, isTerminalStatus } from "@/components/StatusBadge";
import { api } from "@/lib/api";
import { useJobEvents } from "@/lib/useJobEvents";
import type { BatchPublic, JobEventPublic, JobPublic, LogTailPublic } from "@/lib/types";

function describeEvent(evt: JobEventPublic): string {
  const p = evt.payload;
  const parts: string[] = [`#${evt.seq} ${evt.type}`];
  const push = (label: string, value: unknown) => {
    if (value !== undefined && value !== null && value !== "") parts.push(`${label}=${String(value)}`);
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
      push("第", `${String(p.attempt ?? "")}次尝试`);
      break;
    case "chunk_attempt":
      push("章", p.chapter);
      push("块", `${String(p.chunk ?? "")}/${String(p.total_chunks ?? "")}`);
      push("第", `${String(p.attempt ?? "")}次`);
      push("状态", p.ok ? "通过" : "失败");
      if (p.cached) parts.push("命中缓存");
      if (p.passthrough) parts.push("原样透传");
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
      parts.push("已取消");
      break;
    default:
      break;
  }
  return parts.join(" · ");
}

function stageText(job: JobPublic, events: JobEventPublic[] = []): string {
  if (job.current_stage === "toc") return "翻译目录";
  if (job.current_stage === "images") return "翻译图片";
  if (job.current_stage === "done") return "已收尾";
  if (job.current_stage === "chapters" || job.current_chapter != null) {
    // 当前尝试次数来自最近一条 chunk_started（任务行只有章/块没有尝试号）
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

export default function BatchDetailPage() {
  const params = useParams<{ id: string }>();
  const batchId = params.id;
  const [batch, setBatch] = useState<BatchPublic | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [log, setLog] = useState<LogTailPublic | null>(null);
  const [busyJob, setBusyJob] = useState<string | null>(null);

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

  const act = async (job: JobPublic, fn: (id: string) => Promise<unknown>) => {
    setBusyJob(job.id);
    try {
      await fn(job.id);
      await load();
    } catch (e) {
      alert(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyJob(null);
    }
  };

  const onClearCache = async (job: JobPublic) => {
    if (!window.confirm(`确定清除《${job.display_name}》的翻译缓存吗？下次翻译将从头开始。`)) return;
    await act(job, (id) => api.clearJobCache(id));
  };

  if (error && !batch) {
    return (
      <>
        <h1>批次详情</h1>
        <div className="error-box">{error}</div>
        <Link href="/">返回任务列表</Link>
      </>
    );
  }
  if (!batch) return <p className="muted">加载中…</p>;

  const headerProgress = batchProgress(batch.jobs);

  return (
    <>
      <h1>批次详情</h1>
      <p className="muted">
        创建于 {new Date(batch.created_at).toLocaleString()} · 目标语言 {batch.target_lang} ·
        供应商 {batch.provider_name ?? "—"}（{batch.provider_model ?? ""}） · 共{" "}
        {batch.jobs.length} 本
      </p>
      <div className="toolbar">
        <ProgressBar
          completed={headerProgress.completed}
          total={headerProgress.total}
          completedChunks={headerProgress.unit === "chunk" ? headerProgress.completed : undefined}
          totalChunks={headerProgress.unit === "chunk" ? headerProgress.total : undefined}
        />
        <span className="muted">
          {headerProgress.note
            ? `${headerProgress.note}；`
            : "按各书块数加权的批次进度；"}
          关闭此页面不会停止正在进行的翻译
        </span>
      </div>
      {error && <div className="error-box">{error}</div>}

      {batch.jobs.map((job) => (
        <section
          key={job.id}
          className="card"
          style={job.id === selectedJobId ? { borderColor: "var(--accent)" } : undefined}
        >
          <div className="toolbar" style={{ marginBottom: "0.4rem" }}>
            <strong>{job.display_name}</strong>
            <StatusBadge status={job.status} />
            <span style={{ flex: 1 }} />
            <button
              type="button"
              onClick={() => setSelectedJobId(job.id)}
              disabled={job.id === selectedJobId}
            >
              {job.id === selectedJobId ? "查看中" : "查看进度/日志"}
            </button>
          </div>
          <dl className="kv">
            <dt>进度</dt>
            <dd>
              <ProgressBar
                completed={job.completed_chapters}
                total={job.total_chapters}
                completedChunks={job.completed_chunks}
                totalChunks={job.total_chunks}
              />
              {"  "}
              <span className="muted">
                {job.id === selectedJobId ? stageText(job, events) : stageText(job)}
                {etaText(job) ? ` · ${etaText(job)}` : ""}
                {` · 章节 ${job.completed_chapters}/${job.total_chapters}`}
              </span>
            </dd>
            <dt>并发数</dt>
            <dd>
              {job.concurrency > 1
                ? `${job.concurrency}（章节/块并行；术语一致性靠后波次收敛）`
                : "1（串行，完全一致的旧行为）"}
            </dd>
            <dt>供应商</dt>
            <dd>
              {job.provider_name ?? "—"} · {job.provider_model ?? ""}
            </dd>
            {job.failed_chapters.length > 0 && (
              <>
                <dt>失败/未完成章节</dt>
                <dd>{job.failed_chapters.join("、")}</dd>
              </>
            )}
            {job.status === "completed_with_failures" && (
              <>
                <dt>说明</dt>
                <dd>
                  译本已生成，但未完成章节仍是原文或译文不完整；可点「续译」继续补齐。
                </dd>
              </>
            )}
            {job.error && (
              <>
                <dt>错误</dt>
                <dd>{job.error}</dd>
              </>
            )}
          </dl>
          <div className="actions">
            {isActiveStatus(job.status) && (
              <button
                className="danger"
                disabled={busyJob === job.id}
                onClick={() => void act(job, (id) => api.cancelJob(id))}
              >
                取消翻译
              </button>
            )}
            {isTerminalStatus(job.status) && (
              <button
                className="primary"
                disabled={busyJob === job.id}
                onClick={() => void act(job, (id) => api.retryJob(id))}
              >
                续译
              </button>
            )}
            {job.has_output && (
              <a className="button-link primary" href={api.downloadUrl(job.id)}>
                下载译本（{job.output_file}）
              </a>
            )}
            {!isActiveStatus(job.status) && (
              <button disabled={busyJob === job.id} onClick={() => void onClearCache(job)}>
                清除缓存
              </button>
            )}
          </div>
        </section>
      ))}

      <h2>实时进度{selectedJob ? `：${selectedJob.display_name}` : ""}</h2>
      <p className="muted">
        {closed
          ? "翻译已结束，事件流已关闭。"
          : sseConnected
            ? "实时推送中（SSE）；同时每 3 秒轮询兜底，断线会自动补发。"
            : polling
              ? "轮询兜底中（约 3 秒延迟），SSE 正在重连。"
              : "连接中断，正在重试…"}
        {lastDataAt
          ? ` 最近更新于 ${new Date(lastDataAt).toLocaleTimeString()}。`
          : ""}
      </p>
      <div className="event-box">
        {events.length === 0 ? (
          <span className="event-meta">暂无事件（任务尚未开始，或正在轮询兜底）</span>
        ) : (
          events.slice(-80).map((evt) => (
            <div
              key={evt.seq}
              className={
                evt.type === "chunk_attempt" && evt.payload.ok === false
                  ? "event-bad"
                  : evt.type === "chunk_attempt" && evt.payload.ok === true
                    ? "event-ok"
                    : undefined
              }
            >
              {describeEvent(evt)}
            </div>
          ))
        )}
      </div>

      <h2>诊断日志尾巴{log?.log_file ? `：${log.log_file}` : ""}</h2>
      <div className="log-box">
        {log && log.lines.length > 0
          ? log.lines.join("\n")
          : "暂无日志（任务开始翻译后这里会出现每块每次尝试的记录）"}
      </div>
      <p>
        <Link href="/">返回任务列表</Link>
      </p>
    </>
  );
}
