"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowUpRight, Ban, BookOpen, Download, Plus, RefreshCw, RotateCcw, Trash2 } from "lucide-react";

import { Cover } from "@/components/Cover";
import { ConfirmBubble, DropdownMenu } from "@/components/Overlays";
import { ProgressBar } from "@/components/ProgressBar";
import { Segmented } from "@/components/Segmented";
import { StatusBadge, isActiveStatus, isTerminalStatus } from "@/components/StatusBadge";
import { useToast } from "@/components/Toast";
import { api } from "@/lib/api";
import { parseBookName } from "@/lib/bookName";
import { formatCreatedAt } from "@/lib/format";
import type { BatchPublic, JobPublic } from "@/lib/types";

type FilterKey = "all" | "active" | "done" | "failed";

const STEP_LABELS = ["解析书籍", "章节翻译", "目录图片", "收尾合并"] as const;

/** 后端 current_stage → 步骤轨位置（§6.2 阶段映射表） */
function stageInfo(job: JobPublic): { label: string; step: number } {
  if (job.status === "queued") return { label: "排队中", step: -1 };
  switch (job.current_stage) {
    case "parsing":
      return { label: "解析书籍", step: 0 };
    case "chapters":
      return { label: "章节翻译", step: 1 };
    case "toc":
      return { label: "翻译目录", step: 2 };
    case "images":
      return { label: "翻译图片", step: 2 };
    case "finalizing":
      return { label: "收尾合并", step: 3 };
    case "done":
      return { label: "已完成", step: 3 };
    default:
      if (job.current_chapter != null) return { label: "章节翻译", step: 1 };
      if (job.status === "running" || job.status === "cancelling") return { label: "章节翻译", step: 1 };
      return { label: job.current_stage ?? "—", step: -1 };
  }
}

function StepTrack({ step }: { step: number }) {
  return (
    <span className="step-track" aria-hidden="true">
      {STEP_LABELS.map((label, i) => (
        <span
          key={label}
          className={`step-dot${i < step ? " past" : ""}${i === step ? " current" : ""}`}
        />
      ))}
    </span>
  );
}

function JobActions({ job, onChanged }: { job: JobPublic; onChanged: () => void }) {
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

  const menuItems = [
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
  ];

  return (
    <span className="actions" style={{ justifyContent: "flex-end" }}>
      <Link
        className="btn btn-secondary btn-sm"
        href={`/batches/${job.batch_id}`}
        aria-label={`查看《${parsed.title}》进度与日志`}
      >
        查看
        <ArrowUpRight size={14} strokeWidth={1.5} aria-hidden="true" />
      </Link>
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
        <DropdownMenu items={menuItems} ariaLabel={`《${parsed.title}》更多操作`} disabled={busy} />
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
  );
}

function TaskRow({ job, index, onChanged }: { job: JobPublic; index: number; onChanged: () => void }) {
  const router = useRouter();
  const parsed = parseBookName(job.display_name);
  const stage = stageInfo(job);
  const isRunning = job.status === "running" || job.status === "cancelling";

  // 完成瞬间徽章回弹一次（§6.2）：仅当本页存活期间从进行中变为已完成时触发
  const prevStatus = useRef(job.status);
  const [pop, setPop] = useState(false);
  useEffect(() => {
    const prev = prevStatus.current;
    if (isActiveStatus(prev) && job.status === "completed") {
      setPop(true);
      const t = setTimeout(() => setPop(false), 400);
      prevStatus.current = job.status;
      return () => clearTimeout(t);
    }
    prevStatus.current = job.status;
  }, [job.status]);

  const open = () => router.push(`/batches/${job.batch_id}`);

  return (
    <div
      className={`card card-interactive task-row${isRunning ? " is-running" : ""}`}
      style={{ animationDelay: `${Math.min(index, 8) * 40}ms` }}
      role="link"
      tabIndex={0}
      aria-label={`查看《${parsed.title}》批次详情`}
      title={job.display_name}
      onClick={open}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          open();
        }
      }}
    >
      <Cover name={parsed.title} width={44} height={62} />
      <div className="task-row-main">
        <div className="book-title task-row-title" title={job.display_name}>
          {parsed.title}
          <span className="epub-chip">.epub</span>
        </div>
        {(parsed.author || parsed.meta) && (
          <div className="book-author">
            {[parsed.author, parsed.meta].filter(Boolean).join(" · ")}
          </div>
        )}
        <div className="task-row-meta">
          <span>{job.target_lang}</span>
          {" · "}
          <span>{job.provider_name ?? "—"}</span>
          {job.provider_model && (
            <>
              {" · "}
              <span className="mono">{job.provider_model}</span>
            </>
          )}
        </div>
        {job.status === "completed_with_failures" && (
          <div className="row-note warn">未完成章节仍是原文/残缺译文，下载前请留意</div>
        )}
        {job.error && <div className="row-note err">错误：{job.error}</div>}
      </div>

      <div className="task-row-mid">
        <span className="actions">
          <StatusBadge status={job.status} pop={pop} />
        </span>
        <span className="step-labels">
          <StepTrack step={stage.step} />
          {stage.label}
        </span>
      </div>

      <div className="task-row-right">
        <ProgressBar
          completed={job.completed_chapters}
          total={job.total_chapters}
          completedChunks={job.completed_chunks}
          totalChunks={job.total_chunks}
          status={job.status}
        />
        <span className="created-at">创建于 {formatCreatedAt(job.created_at)}</span>
        <span onClick={(e) => e.stopPropagation()}>
          <JobActions job={job} onChanged={onChanged} />
        </span>
      </div>
    </div>
  );
}

export default function HomePage() {
  const [batches, setBatches] = useState<BatchPublic[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<FilterKey>("all");
  const [spinKey, setSpinKey] = useState(0);

  const load = useCallback(async () => {
    try {
      const data = await api.listBatches();
      setBatches(data.batches);
      setError(null);
    } catch (e) {
      setError(
        `连不上后端服务（请确认已通过 python main.py web 启动，或开发模式下 FastAPI 在 6680 端口运行）：${
          e instanceof Error ? e.message : String(e)
        }`,
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 5000);
    return () => clearInterval(timer);
  }, [load]);

  const jobs = batches.flatMap((b) => b.jobs);
  const activeCount = jobs.filter((j) => isActiveStatus(j.status)).length;
  const doneCount = jobs.filter((j) => j.status === "completed" || j.status === "completed_with_failures").length;
  const failedCount = jobs.filter((j) => j.status === "failed" || j.status === "interrupted").length;
  const totalChunksDone = jobs.reduce((s, j) => s + j.completed_chunks, 0);

  const filtered =
    filter === "all"
      ? jobs
      : filter === "active"
        ? jobs.filter((j) => isActiveStatus(j.status))
        : filter === "done"
          ? jobs.filter((j) => j.status === "completed" || j.status === "completed_with_failures")
          : jobs.filter((j) => j.status === "failed" || j.status === "interrupted");

  const onRefresh = () => {
    setSpinKey((k) => k + 1);
    void load();
  };

  return (
    <>
      <div className="page-head">
        <div className="overline">翻译工坊</div>
        <div className="page-head-row">
          <h1 className="page-title">翻译任务</h1>
          <span className="spacer" />
          <button type="button" className="btn btn-secondary" onClick={onRefresh} aria-label="刷新任务列表">
            <span key={spinKey} className={spinKey > 0 ? "spin-once" : undefined} style={{ display: "inline-flex" }}>
              <RefreshCw size={15} strokeWidth={1.5} aria-hidden="true" />
            </span>
            刷新
          </button>
          <Link className="btn btn-primary" href="/batches/new">
            <Plus size={15} strokeWidth={1.5} aria-hidden="true" />
            新建翻译
          </Link>
        </div>
      </div>

      {error && <div className="error-box">{error}</div>}
      {loading && <p className="muted">加载中…</p>}

      {!loading && !error && jobs.length === 0 && (
        <div className="card empty-state">
          <span className="empty-icon">
            <BookOpen size={48} strokeWidth={1.25} aria-hidden="true" />
          </span>
          <div className="empty-title">书架还是空的</div>
          <p className="empty-desc">上传第一本 EPUB 开始翻译，或先去供应商设置里配置模型。</p>
          <Link className="btn btn-primary" href="/batches/new">
            <Plus size={15} strokeWidth={1.5} aria-hidden="true" />
            新建翻译
          </Link>
        </div>
      )}

      {jobs.length > 0 && (
        <>
          <div className="stats-strip" aria-label="任务统计">
            <div className="stat-cell">
              <div className="stat-label">进行中</div>
              <div className="stat-value">{activeCount}</div>
            </div>
            <div className="stat-cell">
              <div className="stat-label">已完成</div>
              <div className="stat-value">{doneCount}</div>
            </div>
            <div className="stat-cell">
              <div className="stat-label">累计翻译块</div>
              <div className="stat-value">{totalChunksDone}</div>
            </div>
          </div>

          <div style={{ marginBottom: "var(--s-4)" }}>
            <Segmented<FilterKey>
              ariaLabel="按状态过滤任务"
              value={filter}
              onChange={setFilter}
              options={[
                { value: "all", label: "全部", count: jobs.length },
                { value: "active", label: "进行中", count: activeCount },
                { value: "done", label: "已完成", count: doneCount },
                { value: "failed", label: "失败", count: failedCount },
              ]}
            />
          </div>

          {filtered.length === 0 ? (
            <div className="well-box muted">该分类下暂无任务。</div>
          ) : (
            <div className="task-list">
              {filtered.map((job, i) => (
                <TaskRow key={job.id} job={job} index={i} onChanged={() => void load()} />
              ))}
            </div>
          )}
        </>
      )}
    </>
  );
}
