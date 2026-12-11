export function progressPercent(completed: number, total: number): number {
  if (!total) return 0;
  return Math.min(100, Math.round((completed / total) * 100));
}

export function ProgressBar({ completed, total }: { completed: number; total: number }) {
  const pct = progressPercent(completed, total);
  return (
    <span className="progress-wrap" title={`${completed}/${total} 章`}>
      <span className="progress-bar" style={{ width: `${pct}%` }} />
      <span className="progress-text">
        {total ? `${completed}/${total} 章 · ${pct}%` : "—"}
      </span>
    </span>
  );
}
