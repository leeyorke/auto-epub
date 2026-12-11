"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";

import { ProgressBar } from "@/components/ProgressBar";
import { StatusBadge, isActiveStatus, isTerminalStatus } from "@/components/StatusBadge";
import { api } from "@/lib/api";
import type { BatchPublic, JobPublic } from "@/lib/types";

function JobActions({ job, onChanged }: { job: JobPublic; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await fn();
      onChanged();
    } catch (e) {
      alert(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <span className="actions">
      <Link className="button-link" href={`/batches/${job.batch_id}`}>
        查看
      </Link>
      {isActiveStatus(job.status) && (
        <button disabled={busy} onClick={() => void run(() => api.cancelJob(job.id))}>
          取消
        </button>
      )}
      {isTerminalStatus(job.status) && (
        <button disabled={busy} onClick={() => void run(() => api.retryJob(job.id))}>
          续译
        </button>
      )}
      {job.has_output && (
        <a className="button-link" href={api.downloadUrl(job.id)}>
          下载
        </a>
      )}
    </span>
  );
}

export default function HomePage() {
  const [batches, setBatches] = useState<BatchPublic[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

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

  const jobs = batches.flatMap((b) => b.jobs.map((j) => ({ batch: b, job: j })));

  return (
    <>
      <div className="toolbar">
        <h1 style={{ margin: 0 }}>翻译任务</h1>
        <span style={{ flex: 1 }} />
        <button onClick={() => void load()}>刷新</button>
        <Link className="button-link primary" href="/batches/new">
          新建翻译
        </Link>
      </div>

      {error && <div className="error-box">{error}</div>}
      {loading && <p className="muted">加载中…</p>}
      {!loading && !error && jobs.length === 0 && (
        <div className="card">
          还没有任何翻译任务。点右上角「新建翻译」上传 EPUB 开始，或先去供应商设置里配置模型。
        </div>
      )}

      {jobs.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>书名</th>
              <th>目标语言</th>
              <th>供应商 / 模型</th>
              <th>状态</th>
              <th>进度</th>
              <th>阶段</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {jobs.map(({ job }) => (
              <tr key={job.id}>
                <td>
                  <Link href={`/batches/${job.batch_id}`}>{job.display_name}</Link>
                  {job.status === "completed_with_failures" && (
                    <div className="muted">未完成章节仍是原文/残缺译文，下载前请留意</div>
                  )}
                  {job.error && <div className="muted">错误：{job.error}</div>}
                </td>
                <td>{job.target_lang}</td>
                <td>
                  {job.provider_name ?? "—"}
                  <div className="muted">{job.provider_model ?? ""}</div>
                </td>
                <td>
                  <StatusBadge status={job.status} />
                </td>
                <td>
                  <ProgressBar
                    completed={job.completed_chapters}
                    total={job.total_chapters}
                    completedChunks={job.completed_chunks}
                    totalChunks={job.total_chunks}
                  />
                </td>
                <td>{job.current_stage ?? "—"}</td>
                <td>
                  <JobActions job={job} onChanged={() => void load()} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
