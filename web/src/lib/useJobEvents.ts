"use client";

import { useEffect, useRef, useState } from "react";

import { jobEventsUrl } from "./api";
import type { JobEventPublic } from "./types";

const TERMINAL = new Set([
  "completed",
  "completed_with_failures",
  "failed",
  "cancelled",
  "interrupted",
]);

/**
 * 订阅单本书任务的 SSE 事件流。
 * - 断线自动以 ?after={lastSeq} 重连补发（服务端按 seq 回放）；
 * - 连接失败时 connected=false，调用方据此切到轮询兜底展示；
 * - 任务进入终态且事件追平后关闭连接（服务端也会主动关流）。
 */
export function useJobEvents(jobId: string | null, enabled = true) {
  const [events, setEvents] = useState<JobEventPublic[]>([]);
  const [connected, setConnected] = useState(false);
  const lastSeqRef = useRef(0);

  useEffect(() => {
    setEvents([]);
    lastSeqRef.current = 0;
    if (!jobId || !enabled) {
      setConnected(false);
      return;
    }

    let source: EventSource | null = null;
    let closed = false;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;

    const connect = () => {
      if (closed) return;
      source = new EventSource(jobEventsUrl(jobId, lastSeqRef.current));
      source.onopen = () => setConnected(true);
      source.onerror = () => {
        setConnected(false);
        source?.close();
        if (!closed) retryTimer = setTimeout(connect, 3000);
      };
      const onEvent = (evt: MessageEvent) => {
        try {
          const data = JSON.parse(evt.data) as JobEventPublic;
          if (data.seq <= lastSeqRef.current) return;
          lastSeqRef.current = data.seq;
          setEvents((prev) => [...prev.slice(-199), data]);
          if (TERMINAL.has(data.type)) {
            // 终态事件已达，服务端随后关流；本地顺手关掉防重试
            closed = true;
            source?.close();
          }
        } catch {
          // 心跳/坏帧忽略
        }
      };
      // 服务端按 event.type 发具名事件；同时兜底默认 message
      for (const name of [
        "job_started",
        "chapter_started",
        "chunk_attempt",
        "chapter_done",
        "stage_started",
        "job_done",
        "job_failed",
        "job_cancelled",
      ]) {
        source.addEventListener(name, onEvent as EventListener);
      }
      source.onmessage = onEvent as (ev: MessageEvent) => void;
    };

    connect();
    return () => {
      closed = true;
      if (retryTimer) clearTimeout(retryTimer);
      source?.close();
      setConnected(false);
    };
  }, [jobId, enabled]);

  return { events, connected };
}
