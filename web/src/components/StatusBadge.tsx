import type { JobStatus } from "@/lib/types";

const LABELS: Record<JobStatus, string> = {
  queued: "等待中",
  running: "翻译中",
  cancelling: "取消中",
  completed: "已完成",
  completed_with_failures: "部分完成",
  failed: "失败",
  cancelled: "已取消",
  interrupted: "已中断",
};

export function isActiveStatus(status: JobStatus): boolean {
  return status === "queued" || status === "running" || status === "cancelling";
}

export function isTerminalStatus(status: JobStatus): boolean {
  return !isActiveStatus(status);
}

export function statusLabel(status: JobStatus): string {
  return LABELS[status] ?? status;
}

/**
 * 状态徽章（DESIGN §5.2）：高 22px 胶囊 + 左侧 6px 圆点。
 * 翻译中金色圆点带向外扩散脉冲环；其余状态为静态圆点（颜色+文字+形态三重编码）。
 * `pop` 用于「进行中 → 已完成」瞬间的回弹庆祝（§6.2、§10）。
 */
export function StatusBadge({ status, pop = false }: { status: JobStatus; pop?: boolean }) {
  return (
    <span className={`badge badge-${status}${pop ? " badge-pop" : ""}`}>
      <span className="badge-dot" aria-hidden="true" />
      {LABELS[status] ?? status}
    </span>
  );
}
