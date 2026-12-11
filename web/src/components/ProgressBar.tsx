import type { JobPublic, JobStatus } from "@/lib/types";

export function progressPercent(completed: number, total: number): number {
  if (!total) return 0;
  return Math.min(100, Math.round((completed / total) * 100));
}

export interface ProgressMeasure {
  completed: number;
  total: number;
  /** chunk = 块口径（主进度条）；chapter = 回落章口径 */
  unit: "chunk" | "chapter";
}

const TERMINAL = new Set([
  "completed",
  "completed_with_failures",
  "failed",
  "cancelled",
  "interrupted",
]);

/** 单本书的进度口径：有块分母时用块口径，否则回落章口径。 */
export function jobProgress(job: JobPublic): ProgressMeasure {
  if (job.total_chunks > 0) {
    return { completed: job.completed_chunks, total: job.total_chunks, unit: "chunk" };
  }
  return {
    completed: job.completed_chapters,
    total: job.total_chapters,
    unit: "chapter",
  };
}

/**
 * 整批进度口径：按各书块数加权。约定——只要任一进行中的书没有块数据
 * （还没轮到它跑、预扫描分母尚为 0），头部回落整批章口径并注明，避免
 * 中途切换口径导致百分比跳变。
 */
export function batchProgress(jobs: JobPublic[]): ProgressMeasure & { note: string | null } {
  const fallback = (): ProgressMeasure & { note: string | null } => ({
    completed: jobs.reduce((s, j) => s + j.completed_chapters, 0),
    total: jobs.reduce((s, j) => s + j.total_chapters, 0),
    unit: "chapter",
    note: "部分书籍尚无块数据，头部按章节口径汇总",
  });
  if (jobs.length === 0) return { completed: 0, total: 0, unit: "chapter", note: null };
  if (jobs.some((j) => !TERMINAL.has(j.status) && j.total_chunks <= 0)) {
    return fallback();
  }
  const total = jobs.reduce((s, j) => s + j.total_chunks, 0);
  if (total <= 0) return fallback();
  return {
    completed: jobs.reduce((s, j) => s + j.completed_chunks, 0),
    total,
    unit: "chunk",
    note: null,
  };
}

/** 块粒度 ETA：按本轮已完成块数与已用时长粗估剩余（必带「约」）。 */
export function etaText(job: JobPublic): string | null {
  if (TERMINAL.has(job.status)) return null;
  if (!job.started_at || job.completed_chunks <= 0 || job.total_chunks <= job.completed_chunks) {
    return null;
  }
  const started = new Date(job.started_at).getTime();
  if (Number.isNaN(started)) return null;
  const elapsedSec = (Date.now() - started) / 1000;
  if (elapsedSec <= 0) return null;
  const perChunk = elapsedSec / job.completed_chunks;
  const remainSec = perChunk * (job.total_chunks - job.completed_chunks);
  const mins = Math.max(1, Math.round(remainSec / 60));
  return `预计剩余约 ${mins} 分钟`;
}

/**
 * 进度条（DESIGN §5.3）：条本身不叠字——[条] 右侧并排 mono 百分比，
 * 下方一行小字写 `33 / 43 块`。进行中为刷金渐变 + 流光；完成切翠玉；失败绯红。
 * 宽度变化走 600ms 过渡，轮询/SSE 更新时滑动而非跳变。
 */
export function ProgressBar({
  completed,
  total,
  completedChunks,
  totalChunks,
  status,
  hero = false,
}: {
  completed: number;
  total: number;
  completedChunks?: number;
  totalChunks?: number;
  /** 任务状态决定填充色：running/cancelling 流光金、completed 翠玉、failed 绯红 */
  status?: JobStatus;
  /** 英雄区大进度条（12px 高） */
  hero?: boolean;
}) {
  const useChunks = totalChunks != null && totalChunks > 0;
  const done = useChunks ? (completedChunks ?? 0) : completed;
  const denom = useChunks ? (totalChunks as number) : total;
  const unit = useChunks ? "块" : "章";
  const pct = progressPercent(done, denom);

  const variant =
    status === "failed"
      ? "failed"
      : status === "completed" || status === "completed_with_failures" || pct >= 100
        ? "done"
        : status === "running" || status === "cancelling"
          ? "running"
          : "";

  return (
    <div className="progress-block">
      <div className="progress-row">
        <div
          className={`progress${hero ? " hero" : ""}${variant ? ` ${variant}` : ""}`}
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
          aria-valuetext={denom ? `${done} / ${denom} ${unit}，${pct}%` : "暂无进度"}
        >
          <i style={{ width: `${pct}%` }} />
        </div>
        <span className={`progress-pct${hero ? " hero-pct" : ""}`}>
          {denom ? `${pct}%` : "—"}
        </span>
      </div>
      <span className="progress-sub">
        {denom ? `${done} / ${denom} ${unit}` : "暂无进度数据"}
      </span>
    </div>
  );
}
