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

export function StatusBadge({ status }: { status: JobStatus }) {
  return <span className={`badge badge-${status}`}>{LABELS[status] ?? status}</span>;
}

export function statusLabel(status: JobStatus): string {
  return LABELS[status] ?? status;
}
